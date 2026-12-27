"""Notes for the next visit (migration 059, app/next_time.py): kept word for word, on top of the next visit until Done, for the physician and the technician. Real PostgreSQL, synthetic patients only."""
import uuid

import psycopg
import pytest

from tests.test_integrity import h, new_visit, owner_rows  # noqa: F401
from tests.test_join_charts import joined, separate, two, visit
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_physician_draft_races import parallel
from tests.review_util import sign_confirming

GONIO = "do gonioscopy"
PLAIN = "Lens OS 2+ nuclear sclerosis. Assessment: cataract OS. Plan: monitor, return in 1 year."


def keep(env, h, eid, words=GONIO, nid=None, who="provider"):  # noqa: F811
    nid = nid or str(uuid.uuid4())
    return nid, env["client"].post(f"/encounters/{eid}/next-time", headers=h[who], json={"next_id": nid, "words": words})


def kept(env, h, eid, words=GONIO):  # noqa: F811
    nid, r = keep(env, h, eid, words)
    assert r.status_code == 200, r.text
    return nid


def press(env, h, nid, do, eid=None, who="provider"):  # noqa: F811
    return env["client"].post(f"/next-time/{nid}", headers=h[who], json={"do": do, "encounter_id": eid})


def on_visit(env, h, eid, who="provider"):  # noqa: F811
    """[(place, words)] as this visit's page shows them."""
    r = env["client"].get(f"/encounters/{eid}", headers=h[who])
    assert r.status_code == 200, r.text
    return [(n["place"], n["words"]) for n in r.json()["context"]["next_time"]]


def signed(env, h, pid=None, text=PLAIN, words=None):  # noqa: F811
    """A signed visit at which these words were kept: (visit, patient, note)."""
    eid, pid, _, body = new_visit(env["client"], h, text, pid=pid)
    nid = kept(env, h, eid, words) if words else None
    r = sign_confirming(env["client"], h["provider"], eid, body)
    assert r.status_code == 200, r.text
    return eid, pid, nid


def cancel(env, h, eid):  # noqa: F811
    return env["client"].post(f"/encounters/{eid}/cancel", headers=h["provider"], json={"reason": "opened by mistake", "seen": ["measurements", "a draft note"]})


def test_said_at_one_visit_it_stands_at_the_next_until_done(env, h):  # noqa: F811
    first, pid, nid = signed(env, h, words="If the pressure is above 21 next time, add timolol.")
    said = "If the pressure is above 21 next time, add timolol."
    assert on_visit(env, h, first) == [("kept", said)]                  # the signed visit says what was kept there
    second = visit(env, h, pid)
    for who in ("provider", "technician"):
        x = env["client"].get(f"/encounters/{second}", headers=h[who]).json()["context"]["next_time"]
        assert [(n["place"], n["words"], n["by"]) for n in x] == [("now", said, x[0]["by"])] and x[0]["by"] and x[0]["said_on"]
    r = press(env, h, nid, "done", second, "technician")
    assert r.status_code == 200 and [n["place"] for n in r.json()["next_time"]] == ["done"]
    assert on_visit(env, h, second) == [("done", said)]                 # a wrong press can be undone after a reload too
    assert press(env, h, nid, "open", second, "technician").status_code == 200 and on_visit(env, h, second) == [("now", said)]
    press(env, h, nid, "done", second)
    sign_it(env, h, second)
    assert on_visit(env, h, visit(env, h, pid)) == []


def sign_it(env, h, eid, text=PLAIN):  # noqa: F811
    c = env["client"]
    note = c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": text}).json()
    r = sign_confirming(c, h["provider"], eid, {k: note[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")})
    assert r.status_code == 200, r.text


def test_again_next_time_moves_it_one_visit_on(env, h):  # noqa: F811
    _, pid, nid = signed(env, h, words=GONIO)
    second = visit(env, h, pid)
    assert [n["place"] for n in press(env, h, nid, "again", second, "technician").json()["next_time"]] == ["later"]
    assert press(env, h, nid, "open", second).json()["next_time"][0]["place"] == "now"
    press(env, h, nid, "again", second)
    sign_it(env, h, second)
    third = visit(env, h, pid)
    assert on_visit(env, h, third) == [("now", GONIO)]
    x = env["client"].get(f"/encounters/{third}", headers=h["provider"]).json()["context"]["next_time"][0]
    assert x["said_on"] and x["again_on"]


def test_signing_cancelling_and_nobody_coming_do_not_end_it(env, h):  # noqa: F811
    eid, pid, _, _ = new_visit(env["client"], h, PLAIN)
    nid = kept(env, h, eid)
    assert cancel(env, h, eid).status_code == 200                       # said at a visit that was then cancelled
    second = visit(env, h, pid)
    assert on_visit(env, h, second) == [("now", GONIO)]
    press(env, h, nid, "done", second)
    assert cancel(env, h, second).status_code == 200                    # nobody was seen: the tick does not count
    third = visit(env, h, pid)
    assert on_visit(env, h, third) == [("now", GONIO)]
    press(env, h, nid, "again", third)
    assert cancel(env, h, third).status_code == 200
    assert on_visit(env, h, visit(env, h, pid)) == [("now", GONIO)]


def test_a_note_that_was_taken_back_is_gone_whatever_becomes_of_the_visit(env, h):  # noqa: F811
    eid, pid, _, _ = new_visit(env["client"], h, PLAIN)
    nid = kept(env, h, eid)
    assert press(env, h, nid, "take back", eid, "technician").status_code == 403
    assert press(env, h, nid, "take back", eid).json()["next_time"] == []
    assert press(env, h, nid, "open", eid).status_code == 409
    cancel(env, h, eid)
    second = visit(env, h, pid)
    assert on_visit(env, h, second) == []
    other = kept(env, h, second, "dilate her")
    third_party = press(env, h, other, "take back", None)
    assert third_party.status_code == 403


def test_an_older_visit_does_not_show_what_was_said_after_it(env, h):  # noqa: F811
    old, pid, _, _ = new_visit(env["client"], h, PLAIN)
    with psycopg.connect(env["owner"]) as conn:
        conn.execute("UPDATE encounters SET date_of_service = date_of_service - 3 WHERE encounter_id = %s", (old,))
    kept(env, h, visit(env, h, pid))
    assert on_visit(env, h, old) == []


def test_a_save_that_comes_twice_is_one_note(env, h):  # noqa: F811
    eid, pid, _, _ = new_visit(env["client"], h, PLAIN)
    nid = kept(env, h, eid)
    assert keep(env, h, eid, nid=nid)[1].status_code == 200
    assert keep(env, h, eid, "something else", nid)[1].status_code == 409
    kept(env, h, eid, " Do gonioscopy. ")                               # said again: not twice
    assert on_visit(env, h, eid) == [("kept", GONIO)]
    codes = [r[1].status_code for r in parallel(*[lambda tc: keep({"client": tc}, h, eid, "dilate him")] * 4)]
    assert set(codes) == {200} and len(owner_rows(env, "SELECT 1 FROM next_time_notes WHERE patient_id = %s", pid)) == 2


def test_the_same_words_at_a_later_visit_put_the_old_one_off(env, h):  # noqa: F811
    _, pid, nid = signed(env, h, words=GONIO)
    second = visit(env, h, pid)
    kept(env, h, second, "Do gonioscopy")
    assert on_visit(env, h, second) == [("later", GONIO)]
    assert on_visit(env, h, visit(env, h, pid)) == [("now", GONIO)]


def test_not_a_second_task_list(env, h):  # noqa: F811
    eid, pid, _, _ = new_visit(env["client"], h, PLAIN)
    for k in range(6):
        kept(env, h, eid, f"note number {k}")
    r = keep(env, h, eid, "one more")[1]
    assert r.status_code == 409 and r.json()["detail"]["code"] == "too_many" and "Done" in r.json()["detail"]["message"]
    for bad in ("", "  ", "x" * 501, "nul\0"):
        assert keep(env, h, eid, bad)[1].status_code == 422
    assert not owner_rows(env, "SELECT 1 FROM tasks WHERE patient_id = %s", pid)


def test_who_may_and_for_whom(env, h):  # noqa: F811
    first, pid, nid = signed(env, h, words=GONIO)
    second, stranger = visit(env, h, pid), new_visit(env["client"], h, PLAIN)[0]
    assert keep(env, h, second, who="technician")[1].status_code == 403
    assert keep(env, h, first)[1].status_code == 409                    # signed
    assert press(env, h, nid, "done", stranger).status_code == 409      # another patient's visit is on the screen
    assert press(env, h, nid, "done", first).status_code == 409
    assert press(env, h, nid, "again", None).status_code == 409
    assert press(env, h, str(uuid.uuid4()), "done", second).status_code == 404
    for who in ("frontdesk", "biller"):
        assert press(env, h, nid, "done", second, who).status_code == 403
        x = env["client"].get(f"/patients/{pid}", headers=h[who]).json()
        assert "next_time" not in x and GONIO not in str(x)
    assert on_visit(env, h, second) == [("now", GONIO)]


def test_it_stands_on_the_chart_and_can_be_done_there(env, h):  # noqa: F811
    _, pid, nid = signed(env, h, words=GONIO)
    of = lambda: [(n["words"], bool(n["ended_on"])) for n in env["client"].get(f"/patients/{pid}", headers=h["provider"]).json()["next_time"]]      # noqa: E731
    assert of() == [(GONIO, False)]
    assert press(env, h, nid, "done").status_code == 200 and of() == [(GONIO, True)]
    second = visit(env, h, pid)
    assert on_visit(env, h, second) == []
    assert press(env, h, nid, "open").status_code == 200 and on_visit(env, h, second) == [("now", GONIO)]


def test_the_words_never_change_and_every_look_is_logged(env, h):  # noqa: F811
    _, pid, nid = signed(env, h, words=GONIO)
    with psycopg.connect(env["owner"]) as conn, pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("UPDATE next_time_notes SET words = 'other' WHERE next_id = %s", (nid,))
    log = owner_rows(env, "SELECT * FROM audit_logs WHERE table_name = 'next_time_notes' AND record_id = %s", nid)
    assert {r["action"] for r in log} >= {"CREATE", "READ"}
    who = env["client"].get(f"/patients/{pid}/access", headers=h["admin"])
    assert who.status_code == 200


# ---------- the drug checks ----------

def check(env, h, eid, name):  # noqa: F811
    r = env["client"].post(f"/encounters/{eid}/check-meds", headers=h["provider"], json={"medications": [{"name": name, "eye": "OU", "sig": "bid"}]})
    assert r.status_code == 200, r.text
    return [(a["severity"], a["message"]) for a in r.json() if name in a["message"]]


def test_an_allergy_or_disease_said_in_one_counts_in_the_drug_check(env, h):  # noqa: F811
    first, pid, _, body = new_visit(env["client"], h, PLAIN)
    nid = kept(env, h, first, "remember he is allergic to sulfa and has asthma")
    assert any(s == "stop" for s, _ in check(env, h, first, "sulfacetamide"))
    assert any(s == "stop" for s, _ in check(env, h, first, "timolol"))
    assert sign_confirming(env["client"], h["provider"], first, body).status_code == 200
    titles = lambda: sorted(t["title"] for t in owner_rows(env, "SELECT title FROM tasks WHERE patient_id = %s AND status = 'open' AND kind = 'clinical'", pid))      # noqa: E731
    assert any("sulfa" in t for t in titles()) and any("asthma" in t.lower() for t in titles())
    second = visit(env, h, pid)
    assert any(s == "stop" for s, _ in check(env, h, second, "timolol"))
    before = titles()
    press(env, h, nid, "done", second)
    assert not check(env, h, second, "timolol") and titles() == before   # the reminder stands already


def test_ticked_off_without_being_written_down_makes_the_reminder(env, h):  # noqa: F811
    first, pid, _, _ = new_visit(env["client"], h, PLAIN)
    nid = kept(env, h, first, "remember he is allergic to sulfa")
    cancel(env, h, first)
    press(env, h, nid, "done", visit(env, h, pid), "technician")
    t = owner_rows(env, "SELECT title, role, detail FROM tasks WHERE patient_id = %s AND status = 'open'", pid)
    assert len(t) == 1 and "sulfa" in t[0]["title"] and t[0]["role"] == "technician" and "allergic to sulfa" in t[0]["detail"]


def test_a_note_neither_softens_nor_takes_back_what_was_dictated(env, h):  # noqa: F811
    from app import said_risks
    lists = {"allergies": [], "problems": []}
    said = "He has asthma. Allergic to sulfa."
    plain = said_risks.not_on_chart(lists, said)
    for note in ("ask whether he has asthma", "no asthma after all", "he has no allergies", "do gonioscopy"):
        assert said_risks.not_on_chart({**lists, "next_time": [note]}, said) == plain, note
    assert said_risks.not_on_chart({**lists, "next_time": [said]}, "")[1][0]["description"] == plain[1][0]["description"]


# ---------- two charts ----------

def test_it_survives_a_join_and_a_separation(env, h):  # noqa: F811
    a, b = two(env, h)
    _, _, mine = signed(env, h, pid=a, words="dilate him")
    _, _, theirs = signed(env, h, pid=b, words=GONIO)
    j = joined(env, h, a, b)
    now = visit(env, h, a)
    assert sorted(on_visit(env, h, now)) == [("now", "dilate him"), ("now", GONIO)]
    press(env, h, theirs, "done", now)                                  # at a visit on the chart that stays
    press(env, h, mine, "again", now)
    r = separate(env, h, j)
    assert r.status_code == 200, r.text
    where = {str(n["next_id"]): (str(n["patient_id"]), n["ended_at"]) for n in owner_rows(env, "SELECT * FROM next_time_notes WHERE patient_id IN (%s, %s)", a, b)}
    assert where == {mine: (a, None), theirs: (b, None)}                # not theirs that was seen: open again
    assert on_visit(env, h, visit(env, h, b)) == [("now", GONIO)]
    said = "\n".join(t["detail"] or "" for t in owner_rows(env, "SELECT detail FROM tasks WHERE patient_id = %s AND role = 'technician'", b))
    assert GONIO in said and "stands on this chart again" in said


# ---------- the copy of the record, the search ----------

def test_in_the_copy_of_the_record_and_the_search(env, h):  # noqa: F811
    from tests.test_record_copy import paper, words
    first, pid, nid = signed(env, h, words="he hates the chin rest <b>")
    x = words(paper(env, h, pid))
    assert "Notes of the doctor for the next visit" in x and "he hates the chin rest <b>" in x
    second = visit(env, h, pid)
    kept(env, h, second, "said at an open visit")
    wrong = kept(env, h, second, "never meant")
    press(env, h, wrong, "take back", second)
    x = words(paper(env, h, pid))
    assert "said at an open visit" not in x and "never meant" not in x
    look = lambda q: env["client"].post(f"/encounters/{second}/look-up", headers=h["provider"], json={"question": q}).json()      # noqa: E731
    assert "he hates the chin rest" in str(look("chin rest")) and "never meant" not in str(look("never meant?"))
    assert "he hates the chin rest" in str(look("What is still open?"))
    press(env, h, nid, "done", second)
    assert "he hates the chin rest" not in str(look("What is still open?"))
