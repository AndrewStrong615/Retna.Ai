"""Notes for the next visit (migration 059, app/next_time.py): kept word for word, on top of the next visit until Done, for the physician and the technician. Real PostgreSQL, synthetic patients only."""
import datetime as dt
import random
import threading
import time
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


def test_the_same_words_at_a_later_visit_take_the_place_of_the_old_ones(env, h):  # noqa: F811
    first, pid, nid = signed(env, h, words=GONIO)
    second = visit(env, h, pid)
    again = kept(env, h, second, "Do gonioscopy")
    assert on_visit(env, h, second) == [("kept", "Do gonioscopy")]       # once, not twice
    assert on_visit(env, h, visit(env, h, pid)) == [("now", "Do gonioscopy")]
    assert press(env, h, again, "take back", second).status_code == 200
    assert on_visit(env, h, second) == [("now", GONIO)]                   # what was said at the first visit still stands


def test_only_equal_words_are_the_same(env, h):  # noqa: F811
    eid = new_visit(env["client"], h, PLAIN)[0]
    for w in ("If the pressure is < 12, stop timolol", "If the pressure is > 12, stop timolol", "pressure 1.5", "pressure 15", "+2.00 readers", "-2.00 readers"):
        kept(env, h, eid, w)
    assert len(on_visit(env, h, eid)) == 6


def test_said_again_while_somebody_presses_done(env, h):  # noqa: F811
    """The technician's Done is not stored yet when the physician says the same words again: they are kept."""
    _, pid, nid = signed(env, h, words=GONIO)
    second, out = visit(env, h, pid), {}
    with psycopg.connect(env["owner"]) as conn:
        conn.execute("UPDATE next_time_notes SET ended_at = now(), ended_by = written_by, end_kind = 'done' WHERE next_id = %s", (nid,))
        t = threading.Thread(target=lambda: out.update(r=keep(env, h, second)[1]))
        t.start()
        time.sleep(0.5)
        conn.commit()
    t.join(20)
    assert out["r"].status_code == 200
    sign_it(env, h, second)
    assert on_visit(env, h, visit(env, h, pid)) == [("now", GONIO)]


def test_done_does_not_count_when_the_patient_left(env, h):  # noqa: F811
    c = env["client"]
    _, pid, nid = signed(env, h, words=GONIO)
    a = c.post("/appointments", headers=h["frontdesk"], json={"patient_id": pid, "starts_at": dt.datetime.now(dt.timezone.utc).isoformat(), "provider_id": c.get("/auth/me", headers=h["provider"]).json()["user_id"]}).json()
    second = c.post(f"/appointments/{a['appointment_id']}/check-in", headers=h["frontdesk"], json={}).json()["encounter"]["encounter_id"]
    assert press(env, h, nid, "done", second, "technician").status_code == 200
    assert c.post(f"/appointments/{a['appointment_id']}/status", headers=h["frontdesk"], json={"status": "left"}).status_code == 200
    assert on_visit(env, h, visit(env, h, pid)) == [("now", GONIO)]


def test_a_visit_shows_what_was_said_there_whatever_happened_elsewhere(env, h):  # noqa: F811
    first, pid, _, _ = new_visit(env["client"], h, PLAIN)
    nid = kept(env, h, first)
    press(env, h, nid, "again", visit(env, h, pid))                      # another visit of the same day
    assert on_visit(env, h, first) == [("kept", GONIO)]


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
    press(env, h, nid, "done", second, "technician")
    assert any(s == "stop" for s, _ in check(env, h, second, "timolol"))      # ticked off in the next room a minute ago: the physician of this visit is warned all the same
    assert titles() == before                                           # the reminder stands already
    sign_it(env, h, second)
    assert not check(env, h, visit(env, h, pid), "timolol") and titles() == before


def test_the_warning_says_where_the_words_stand(env, h):  # noqa: F811
    _, pid, _ = signed(env, h, words="remember he is allergic to sulfa")
    second = visit(env, h, pid)
    r = env["client"].post(f"/encounters/{second}/check-meds", headers=h["provider"], json={"medications": [{"name": "sulfacetamide", "eye": "OU", "sig": "bid"}]}).json()
    assert any("in a note for the next visit" in a["message"] + a["source"] for a in r) and all("today" not in a["message"] + a["source"] for a in r)


def test_a_relative_dictated_today_does_not_hide_the_patients_own_allergy(env, h):  # noqa: F811
    _, pid, _ = signed(env, h, words="Remember he is allergic to sulfa.")
    second = visit(env, h, pid)
    env["client"].post(f"/encounters/{second}/process", headers=h["provider"], json={"transcript": "Lens clear OU. His wife has pink eye too. She is allergic to sulfa. Assessment: dry eye. Plan: monitor."})
    assert any(s == "stop" for s, _ in check(env, h, second, "sulfacetamide"))


def test_a_reminder_that_was_answered_is_not_made_again(env, h):  # noqa: F811
    _, pid, nid = signed(env, h, words="remember he is allergic to sulfa")
    of = lambda: owner_rows(env, "SELECT task_id, detail, status FROM tasks WHERE patient_id = %s AND title LIKE 'Allergy%%' ORDER BY created_at", pid)      # noqa: E731
    assert len(of()) == 1 and "Said again" not in of()[0]["detail"]
    r = env["client"].post(f"/tasks/{of()[0]['task_id']}/done", headers=h["technician"], json={"resolution": "asked: he is not allergic, it was his brother"})
    assert r.status_code == 200, r.text
    second = visit(env, h, pid)
    press(env, h, nid, "done", second)
    sign_it(env, h, second)
    assert [t["status"] for t in of()] == ["done"]


def test_done_on_one_note_leaves_the_others_alone(env, h):  # noqa: F811
    first, pid, _, _ = new_visit(env["client"], h, PLAIN)
    kept(env, h, first, "remember he is allergic to sulfa")
    other = kept(env, h, first)
    press(env, h, other, "done", visit(env, h, pid))
    assert not owner_rows(env, "SELECT 1 FROM tasks WHERE patient_id = %s", pid)


def test_narrow_angles_and_asthma_in_a_note(env, h):  # noqa: F811
    _, pid, _ = signed(env, h, words="Narrow angles, do not dilate. He has asthma.")
    second = visit(env, h, pid)
    x = env["client"].get(f"/encounters/{second}", headers=h["technician"]).json()["context"]
    assert "arrow" in str(x["before_drops"])
    r = env["client"].post(f"/encounters/{second}/look-up", headers=h["provider"], json={"question": "Can he take timolol?"})
    assert "He has asthma" in r.text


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


def test_said_or_ticked_off_while_two_people_shared_the_chart(env, h):  # noqa: F811
    a, b = two(env, h)
    _, _, mine = signed(env, h, pid=a, words="dilate him")
    signed(env, h, pid=b, words=GONIO)
    j = joined(env, h, a, b)
    now = visit(env, h, a)                                              # who came? nobody knows afterwards
    press(env, h, mine, "done", now)
    kept(env, h, now, "he is allergic to sulfa, tell me next time")
    kept(env, h, now, GONIO)                                            # the other person's note had the same words
    sign_it(env, h, now)
    assert separate(env, h, j).status_code == 200
    assert ("now", "dilate him") in on_visit(env, h, visit(env, h, a)) and ("now", GONIO) in on_visit(env, h, visit(env, h, a))
    assert ("now", GONIO) in on_visit(env, h, visit(env, h, b))
    for p in (a, b):
        said = "\n".join(t["detail"] or "" for t in owner_rows(env, "SELECT detail FROM tasks WHERE patient_id = %s AND role = 'technician'", p))
        assert "allergic to sulfa" in said, p


# ---------- the dictated sentence and the note ----------

BASE = "Cornea clear both eyes. "


@pytest.mark.parametrize("text, kept_words, out", [
    (BASE + "At the next visit, dilate him. Assessment: dry eye. Plan: tears.", "dilate him", BASE + "Assessment: dry eye. Plan: tears."),
    (BASE + "Next time check the angle.", "check the angle", BASE.strip()),
    (BASE + "Remind me next visit to do gonioscopy.", GONIO, BASE.strip()),
    # what is said behind it may change it, so it is read together with the rest
    (BASE + "At the next visit, dilate the right eye. Sorry, left eye.", "dilate the right eye", None),
    (BASE + "Next time check the angle. No, skip that.", "check the angle", None),
    # more than one thing, or something about today in it
    (BASE + "Next time check the angle and start latanoprost tonight.", "check the angle and start latanoprost tonight", None),
    (BASE + "Next time do gonioscopy and dilate him.", "do gonioscopy and dilate him", None),
    (BASE + "Pressure today 24, next time check the angle.", "check the angle", None),
    # twice, other words, or nothing else: it stays
    (BASE + "Next time check the angle. Next time check the angle.", "check the angle", None),
    (BASE + "Next time check the angles.", "check the angle", None),
    (BASE + "Please remind me at the next visit to look at the optic nerve of the left eye.", "look at the optic nerve of the left eye", BASE.strip()),
    (BASE + "Check the pressure before drops next time.", "check the pressure before drops", BASE.strip()),
    # today's words are the same as those of a note: they are today's, whatever was kept
    (BASE + "Get an MRI of the brain now.", "get an MRI of the brain", None),
    (BASE + "Dilate him now.", "dilate him", None),
    (BASE + "Dilate him.", "dilate him", None),
    (BASE + "Do not dilate him next time.", "dilate him", None),
    (BASE + "Do not start timolol.", "start timolol", None),
    (BASE + "He is not allergic to sulfa.", "he is allergic to sulfa", None),
    # what was said to remember, a condition, a drug or an order may be read for today as well
    (BASE + "Remember he is allergic to sulfa.", "he is allergic to sulfa", None),
    (BASE + "Remember she needs an MRI.", "she needs an MRI", None),
    (BASE + "If the pressure is above 21 next time, add timolol.", "If the pressure is above 21 next time, add timolol", None),
    (BASE + "Next time start timolol.", "start timolol", None),
    # written down without a comma, two things look like one
    (BASE + "Next time check the angle order an MRI of the brain.", "check the angle order an MRI of the brain", None),
    (BASE + "Next time dilate her there is a retinal tear in the left eye.", "dilate her there is a retinal tear in the left eye", None),
])
def test_a_kept_sentence_leaves_the_dictation_only_when_nothing_else_is_in_it(text, kept_words, out):
    from app.next_time import _cut
    assert _cut(text, [kept_words]) == (text if out is None else out)


def test_done_on_the_chart_keeps_the_warning_for_the_rest_of_the_day(env, h):  # noqa: F811
    """The technician presses Done on the chart while the doctor has the visit open: the allergy that is only said there still counts, in the prescription check and in "can she take ..."."""
    _, pid, nid = signed(env, h, words="she is allergic to sulfa, ask which one")
    now = visit(env, h, pid)
    asks = lambda: env["client"].post(f"/encounters/{now}/look-up", headers=h["provider"], json={"question": "Can she take Diamox?"})      # noqa: E731
    before = asks()
    assert before.status_code == 200 and "sulfa" in before.text
    assert press(env, h, nid, "done", who="technician").status_code == 200
    assert check(env, h, now, "acetazolamide 250 mg") and "sulfa" in asks().text


def test_two_open_notes_never_have_the_same_words(env, h):  # noqa: F811
    _, pid, nid = signed(env, h, words=GONIO)
    now = visit(env, h, pid)
    assert press(env, h, nid, "done", now).status_code == 200
    kept(env, h, now, GONIO)
    r = press(env, h, nid, "open", now)
    assert r.status_code == 409 and "kept again" in r.json()["detail"]["message"]


def test_the_note_is_made_without_the_kept_sentence_and_never_without_words(env, h):  # noqa: F811
    c = env["client"]
    eid = new_visit(c, h, PLAIN)[0]
    kept(env, h, eid)
    r = c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": BASE + "Assessment: dry eye. Plan: tears. Remind me next visit to do gonioscopy."})
    assert r.status_code == 200, r.text
    assert r.json()["transcript"].rstrip() == BASE + "Assessment: dry eye. Plan: tears." and "gonioscopy" not in str(r.json()["findings"])
    alone = c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": "Remind me next visit to do gonioscopy."})
    assert alone.status_code == 200 and "transcript" not in alone.json()      # nothing else was said: the words stay as they are


# ---------- any order of steps ----------

THINGS = ["do gonioscopy", "dilate him", "ask about the drops", "check the angle", "look at the disc", "measure thickness", "call his wife", "photo of the lid"]


@pytest.mark.parametrize("seed", range(6))
def test_any_order_of_presses_leaves_what_a_second_count_says(env, h, seed):  # noqa: F811
    """Random visits and presses of two people, who share a chart for a while. After every step a fresh visit must show exactly what is open by a simple count kept beside it."""
    r = random.Random(seed)
    A, B = two(env, h)
    visits, notes, log, j, step, since = {}, {}, [], None, 0, 0          # visits: id -> [whose, status]; notes: id -> dict

    def chart(person):
        return A if j else person

    def verify():
        for p in ((A,) if j else (A, B)):
            v = visit(env, h, chart(p))
            got = sorted(w for place, w in on_visit(env, h, v) if place == "now")
            assert cancel(env, h, v).status_code == 200
            assert got == sorted(n["w"] for n in notes.values() if not n["taken"] and not n["end"] and (j or visits[n["v"]][0] == p)), (seed, log)

    for step in range(1, 21):
        act = r.choice(["visit"] * 3 + ["keep"] * 5 + ["done"] * 3 + ["open", "again", "again", "take back", "cancel", "cancel", "sign", "join", "separate"])
        going = [v for v in visits if visits[v][1] == "open"]
        if act == "join":
            if not j:
                j, since = joined(env, h, A, B), step
        elif act == "separate":
            if not j:
                continue
            assert separate(env, h, j).status_code == 200
            j = None
            for n in notes.values():      # ticked off while two people shared the chart: whose was it? open again, except the same words said again by the same person
                if n["end"] and n["end"][1] > since and not (n["end"][2] == "said again" and visits[n["end"][0]][0] == visits[n["v"]][0]):
                    n["end"] = None
        elif act == "visit" or not going:
            p = r.choice((A, B))
            visits[visit(env, h, chart(p))] = [chart(p), "open"]
        else:
            v = r.choice(going)
            mine = {k: n for k, n in notes.items() if chart(visits[n["v"]][0]) == chart(visits[v][0])}
            if act == "keep":
                w, live = r.choice(THINGS), [n for n in mine.values() if not n["end"] and not n["taken"]]
                same = [n for n in live if n["w"] == w]
                nid, q = keep(env, h, v, w)
                assert q.status_code == (200 if any(n["v"] == v for n in same) or len(live) - len(same) < 6 else 409), (seed, log)
                if q.status_code == 200 and not any(n["v"] == v for n in same):
                    for n in same:
                        n["end"] = (v, step, "said again")
                    notes[nid] = {"v": v, "w": w, "end": None, "taken": False}
            elif act == "cancel":
                assert cancel(env, h, v).status_code == 200
                visits[v][1] = "cancelled"
                for n in notes.values():
                    if n["end"] and n["end"][0] == v and n["end"][2] == "done":
                        n["end"] = None
            elif act == "sign":
                sign_it(env, h, v)
                visits[v][1] = "signed"
            elif mine:
                nid = r.choice(list(mine))
                n, q = notes[nid], press(env, h, nid, act, v)
                assert q.status_code in (200, 403, 409), q.text
                if q.status_code == 200 and not n["taken"]:
                    if act == "done" and not n["end"]:
                        n["end"] = (v, step, "done")
                    elif act == "open":
                        n["end"] = None
                    elif act == "take back":
                        n["taken"] = True
                        for o in notes.values():
                            if o["end"] and o["end"][0] == v and o["end"][2] == "said again" and o["w"] == n["w"]:
                                o["end"] = None
        log.append(act)
        verify()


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
