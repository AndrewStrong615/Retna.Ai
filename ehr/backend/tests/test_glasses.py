"""The glasses prescription written at signing, printed with the take-home page, corrected after signing (app/glasses.py, migration 047)."""
import datetime as dt
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest

from app import glasses, refraction
from tests.review_util import sign_confirming
from tests.test_integrity import h, new_visit, owner_rows  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401

OD, OS = "-2.25 -0.50 x 090 add +2.00 20/20", "-1.75 sphere add +2.00 20/20"
TEXT = "Lens OS 2+ nuclear sclerosis. Assessment: cataract OS. Plan: monitor, return in 1 year."
NONE = {"refraction_od": None, "refraction_os": None}
M = {"refraction_od": OD, "refraction_os": OS}


# ---------- what can be prescribed ----------

def test_the_numbers_of_both_eyes_and_who_wrote_them():
    assert glasses.offer(M, NONE) == {"od": OD, "os": OS, "technician": []}
    assert glasses.offer(M, M)["technician"] == ["OD", "OS"]
    assert glasses.offer(M, {**M, "refraction_os": "-1.50 sphere"})["technician"] == ["OD"]                      # the physician refined one eye, and must hear whose the other number is
    assert glasses.offer({**M, "refraction_os": None}, NONE) is None and glasses.offer(NONE, NONE) is None and glasses.offer({**M, "refraction_od": "-2.25 x 90"}, NONE) is None


@pytest.mark.parametrize("typed", ["balance add +2.00", "balance prism 2 BO"])
def test_a_balance_lens_has_no_numbers_of_its_own(typed):
    with pytest.raises(ValueError, match="balance alone"):
        refraction.tidy(typed)
    assert refraction.tidy("balance 20/400") == "balance 20/400"


@pytest.mark.parametrize("line, cells", [
    ("-2.25 -0.50 x 090 add +2.00 20/20", ["-2.25", "-0.50", "090", "", "+2.00"]), ("plano", ["Plano", "", "", "", ""]), ("balance", ["Balance lens", *"\u2013" * 4]), ("+1.00 +0.75 x 005 prism 2 BO 1 BU 20/25 -2", ["+1.00", "+0.75", "005", "2 BO, 1 BU", ""]),
    ("plano -0.75 x 180", ["Plano", "-0.75", "180", "", ""])])
def test_the_line_as_an_optician_reads_it(line, cells):
    assert glasses._cells(glasses.eye(line)) == cells
    assert glasses.eye(glasses.line(glasses.eye(line))) == glasses.eye(line)


def test_numbers_that_are_missing_are_never_printed_as_plano():
    with pytest.raises(KeyError):
        glasses._cells({})


# ---------- signing ----------

def ready(c, h, tech=None, lines=(OD, OS), text=TEXT, pid=None):
    eid, pid, _, body = new_visit(c, h, text, tech=tech, pid=pid)
    if lines:
        body["findings"].update(refraction_od=lines[0], refraction_os=lines[1])
    return eid, pid, body


def asked(c, h, eid, body):
    f = body["findings"]
    r = c.post(f"/encounters/{eid}/medication-list", headers=h["provider"], json={"medications": [], "assessment_text": f["assessment_text"], "plan_text": f["plan_text"], "follow_up": body["follow_up"],
                                                                                  "refraction_od": f["refraction_od"], "refraction_os": f["refraction_os"]})
    assert r.status_code == 200, r.text
    return r.json()["glasses"]


def seen(offer, on=True):
    return {"od": offer["od"], "os": offer["os"], "on": on}


def signed(c, h, **kw):
    eid, pid, body = ready(c, h, **kw)
    offer = asked(c, h, eid, body)
    r = sign_confirming(c, h["provider"], eid, {**body, "glasses": seen(offer)})
    assert r.status_code == 200, r.text
    return eid, pid


def page(c, h, eid):
    r = c.get(f"/encounters/{eid}/summary", headers=h["frontdesk"])
    assert r.status_code == 200, r.text
    return r.json()


def rows(env, eid):
    return owner_rows(env, "SELECT * FROM prescriptions WHERE encounter_id = %s ORDER BY created_at", eid)


def change(c, h, eid, **body):
    e = c.get(f"/encounters/{eid}", headers=h["provider"]).json()
    was = body.pop("was", e["prescriptions"][-1]["rx_id"] if e["prescriptions"] else None)
    return c.post(f"/encounters/{eid}/glasses", headers=h["provider"], json={"reason": "mistyped", "was": was, "note_version": e["notes"][-1]["version"], **body})


def test_signing_writes_it_and_it_prints_with_the_page(env, h):
    c = env["client"]
    eid, pid, body = ready(c, h)
    offer = asked(c, h, eid, body)
    assert offer["technician"] == [] and not rows(env, eid)                                   # asking saves nothing
    assert sign_confirming(c, h["provider"], eid, {**body, "glasses": seen(offer)}).status_code == 200
    [row] = rows(env, eid)
    today = dt.date.today()
    assert row["od"] == {"sph": -2.25, "cyl": -0.5, "axis": 90, "add": 2.0} and row["os"] == {"sph": -1.75, "add": 2.0} and str(row["written_by"]) and row["expires_on"] == today + dt.timedelta(days=365)
    p = page(c, h, eid)
    g = p["content"]["glasses"]
    assert g["state"] is None and g["eyes"] == [["Right eye (OD)", "-2.25", "-0.50", "090", "", "+2.00"], ["Left eye (OS)", "-1.75", "", "", "", "+2.00"]] and not any("lasses" in t for t in p["tell"])
    chart = c.get(f"/patients/{pid}", headers=h["provider"]).json()
    assert [r["rx_id"] for r in chart["prescriptions"]] == [str(row["rx_id"])]


def test_no_answer_writes_nothing_and_the_desk_asks(env, h):
    c = env["client"]
    for g, asks in (({"glasses": {"od": OD, "os": OS, "on": None}}, True), ({}, True), ({"glasses": {"od": OD, "os": OS, "on": False}}, False)):      # "no prescription" is an answer
        eid, _, body = ready(c, h)
        assert sign_confirming(c, h["provider"], eid, {**body, **g}).status_code == 200
        p = page(c, h, eid)
        assert not rows(env, eid) and p["content"]["glasses"] is None and any("did not say whether a prescription" in t for t in p["tell"]) is asks
    eid, _, _, body = new_visit(c, h, TEXT)                                          # nothing measured: nothing said about glasses
    assert asked(c, h, eid, body) is None and sign_confirming(c, h["provider"], eid, body).status_code == 200
    p = page(c, h, eid)
    assert p["content"]["glasses"] is None and not any("lasses" in t for t in p["tell"])


def test_only_the_signature_writes_glasses(env, h):
    """The older route let any physician put a pair on another one's open visit; it printed under the name of the one who signed."""
    c = env["client"]
    eid, _, body = ready(c, h)
    assert c.post(f"/encounters/{eid}/prescriptions", headers=h["provider"], json={"kind": "glasses", "od": {"sph": 9}, "os": {"sph": 9}}).status_code == 422
    with psycopg.connect(env["owner"]) as conn:                                      # one written before this rule: it is no signed prescription
        conn.execute("SET session_replication_role = replica")
        conn.execute("INSERT INTO prescriptions (clinic_id, encounter_id, kind, od, os, expires_on) SELECT clinic_id, encounter_id, 'glasses', '{\"sph\": 9}', '{\"sph\": 9}', current_date + 99 FROM encounters WHERE encounter_id = %s", (eid,))
    assert sign_confirming(c, h["provider"], eid, {**body, "glasses": {"od": OD, "os": OS, "on": False}}).status_code == 200
    p = page(c, h, eid)
    assert p["content"]["glasses"]["state"] == "unsigned" and p["content"]["glasses"]["eyes"] is None and any("typed at this visit before it was signed" in t for t in p["tell"])      # on file, never lost, not printed
    assert change(c, h, eid, od=OD, os=OS, reason="looked at again: still right").status_code == 201 and page(c, h, eid)["content"]["glasses"]["state"] is None


def standing(c, h, eid):
    return c.get(f"/encounters/{eid}", headers=h["provider"]).json()["glasses"]


def printed(c, h, eid):
    assert c.post(f"/encounters/{eid}/summary/printed", headers=h["frontdesk"], json={"version": page(c, h, eid)["content"]["version"]}).status_code == 201


def desk(env, pid):
    return owner_rows(env, "SELECT * FROM tasks WHERE patient_id = %s AND title LIKE 'Take-home page is out of date%%' AND status = 'open'", pid)


def test_other_numbers_than_the_window_showed_are_never_prescribed(env, h):
    c = env["client"]
    eid, _, body = ready(c, h, tech={"refraction_od": OD, "refraction_os": OS}, lines=None)
    offer = asked(c, h, eid, body)
    assert offer["technician"] == ["OD", "OS"] and (offer["od"], offer["os"]) == (OD, OS)
    assert c.put(f"/encounters/{eid}/findings?confirm=true", headers=h["technician"], json={"refraction_os": "-1.25 sphere"}).status_code == 200
    r = sign_confirming(c, h["provider"], eid, {**body, "glasses": seen(offer)})
    assert r.status_code == 409 and "glasses numbers changed" in r.json()["detail"]["message"] and not rows(env, eid)
    offer = asked(c, h, eid, body)
    assert sign_confirming(c, h["provider"], eid, {**body, "glasses": seen(offer)}).status_code == 200
    assert rows(env, eid)[0]["os"] == {"sph": -1.25}


def test_one_eye_is_no_prescription(env, h):
    c = env["client"]
    eid, _, body = ready(c, h, lines=(OD, None))
    r = sign_confirming(c, h["provider"], eid, {**body, "glasses": {"od": OD, "os": "plano", "on": True}})
    assert r.status_code == 409 and not rows(env, eid)


# ---------- after signing ----------

def test_a_corrected_note_holds_it_until_the_physician_says_so(env, h):
    c = env["client"]
    eid, _ = signed(c, h)
    assert c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "The right and left eyes were swapped."}).status_code == 201
    p = page(c, h, eid)
    assert p["content"]["glasses"]["state"] == "held" and any("Still right" in t for t in p["tell"]) and standing(c, h, eid) == {"state": "held", "on": None, "visit": None, "mine": True}
    n = len(owner_rows(env, "SELECT 1 FROM notes WHERE encounter_id = %s", eid))
    assert change(c, h, eid, od=OD, os=OS, reason="still right").status_code == 201
    assert page(c, h, eid)["content"]["glasses"]["state"] is None and len(owner_rows(env, "SELECT 1 FROM notes WHERE encounter_id = %s", eid)) == n      # confirmed: nothing new in the note
    assert standing(c, h, eid)["state"] is None


def test_a_correction_is_a_new_row_an_amendment_and_a_call_to_the_patient(env, h):
    c = env["client"]
    eid, pid = signed(c, h)
    v = page(c, h, eid)["content"]["version"]
    assert c.post(f"/encounters/{eid}/summary/printed", headers=h["frontdesk"], json={"version": v}).status_code == 201
    assert change(c, h, eid, od="-2.75 -0.50 x 090 add +2.00", os=OS).status_code == 201
    old, new = rows(env, eid)
    assert old["od"]["sph"] == -2.25 and new["od"]["sph"] == -2.75 and new["reason"] == "mistyped"
    p = page(c, h, eid)
    assert p["content"]["glasses"]["eyes"][0][1] == "-2.75" and p["content"]["glasses"]["replaces"] and p["printed"]["out_of_date"]
    assert not p["content"]["corrections"]                                                    # the sheet has the numbers, nothing else: written twice, the older ones stayed on paper
    notes = c.get(f"/encounters/{eid}", headers=h["provider"]).json()["notes"]
    assert notes[-1]["content"]["text"] == f"Glasses prescription: right eye -2.75 -0.50 x 090 add +2.00, left eye {OS}."      # and the note says so
    assert owner_rows(env, "SELECT 1 FROM tasks WHERE patient_id = %s AND title LIKE 'Take-home page is out of date%%' AND status = 'open'", pid)
    assert len(c.get(f"/patients/{pid}", headers=h["provider"]).json()["prescriptions"]) == 1                    # the chart shows the one that counts
    assert change(c, h, eid, withdrawn=True, reason="wrong patient's numbers").status_code == 201
    p = page(c, h, eid)
    assert p["content"]["glasses"]["state"] == "withdrawn" and any("withdrawn" in t for t in p["tell"]) and "2.75" not in str(p["content"])
    assert change(c, h, eid, withdrawn=True).status_code == 409


def test_who_may_correct_it_and_against_what(env, h):
    c = env["client"]
    eid, _ = signed(c, h)
    e = c.get(f"/encounters/{eid}", headers=h["provider"]).json()
    ok = {"od": OD, "os": OS, "reason": "still right", "was": e["prescriptions"][-1]["rx_id"], "note_version": e["notes"][-1]["version"]}
    assert c.post(f"/encounters/{eid}/glasses", headers=h["technician"], json=ok).status_code == 403
    for bad, code in (({"reason": " "}, 422), ({"od": "-2.25 -0.50"}, 422), ({"os": None}, 422), ({"was": None}, 409), ({"note_version": ok["note_version"] - 1}, 409)):
        assert c.post(f"/encounters/{eid}/glasses", headers=h["provider"], json={**ok, **bad}).status_code == code, bad
    assert len(rows(env, eid)) == 1
    open_eid, _, _ = ready(c, h)
    assert c.post(f"/encounters/{open_eid}/glasses", headers=h["provider"], json={**ok, "was": None}).status_code == 409


def test_the_database_keeps_a_signed_one(env, h):
    eid, _ = signed(env["client"], h)
    for q in ("UPDATE prescriptions SET od = '{}' WHERE encounter_id = %s", "DELETE FROM prescriptions WHERE encounter_id = %s", "UPDATE prescriptions SET withdrawn = true WHERE encounter_id = %s"):
        with psycopg.connect(env["owner"]) as conn, pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(q, (eid,))
    with psycopg.connect(env["owner"]) as conn, pytest.raises(psycopg.errors.CheckViolation):      # nobody but the signing physician adds one
        conn.execute("INSERT INTO prescriptions (clinic_id, encounter_id, kind, od, os, expires_on, reason) SELECT clinic_id, encounter_id, 'glasses', '{}', '{}', current_date, 'a reason' FROM encounters WHERE encounter_id = %s", (eid,))


def test_the_database_says_when_it_was_written_and_what_it_must_hold(env, h):
    """In the signing physician's own session: a row dated far ahead would have stayed the newest one for ever."""
    eid, _ = signed(env["client"], h)
    clinic, doctor = owner_rows(env, "SELECT clinic_id, provider_id FROM encounters WHERE encounter_id = %s", eid)[0].values()
    put = ("INSERT INTO prescriptions (clinic_id, encounter_id, kind, od, os, expires_on, reason, written_by, created_at, note_version) "
           "VALUES (%s, %s, 'glasses', %s, '{\"sph\": 1}', current_date + %s, 'a reason', %s, '2099-01-01', 99)")
    def insert(od, days):
        with psycopg.connect(env["owner"]) as conn:
            conn.execute("SELECT set_config('app.user_id', %s, true)", (str(doctor),))
            conn.execute(put, (clinic, eid, od, days, doctor))
    for od, days in (("{}", 30), ('{"cyl": -1}', 30), ('{"sph": 1}', 900), ('{"sph": 1, "cyl": -1}', 30), ('{"balance": true, "add": 2}', 30)):
        with pytest.raises(psycopg.errors.CheckViolation):
            insert(od, days)
    insert('{"sph": 1}', 30)
    row = rows(env, eid)[-1]
    assert row["created_at"].year < 2099 and row["note_version"] < 99


def test_a_correction_at_the_same_moment_always_holds_it(env, h):
    """"Still right" and "Sphere OD was wrong" sent together: whichever comes second must know of the first."""
    c = env["client"]
    for _ in range(8):
        eid, _ = signed(c, h)
        e = c.get(f"/encounters/{eid}", headers=h["provider"]).json()
        still = {"od": OD, "os": OS, "reason": "still right", "was": e["prescriptions"][-1]["rx_id"], "note_version": e["notes"][-1]["version"]}
        with ThreadPoolExecutor(3) as pool:
            a = pool.submit(c.post, f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "Sphere OD was wrong, it is plus."})
            a2 = pool.submit(c.post, f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "The add too."})
            b = pool.submit(c.post, f"/encounters/{eid}/glasses", headers=h["provider"], json=still)
        assert a.result().status_code == a2.result().status_code == 201 and b.result().status_code in (201, 409)      # and no correction is lost
        assert page(c, h, eid)["content"]["glasses"]["state"] == "held"


def test_a_corrected_or_withdrawn_one_at_the_next_visit(env, h):
    """"Last time" is what stands now, not the mistyped numbers of the note."""
    c = env["client"]
    eid, pid = signed(c, h)
    last = lambda: c.get(f"/encounters/{new_visit(c, h, TEXT, pid=pid)[0]}", headers=h["provider"]).json()["context"]["last_refraction"]
    was = last()
    assert (was["od"], was["os"], was.get("corrected")) == (OD, OS, None)
    assert change(c, h, eid, od="+2.25 -0.50 x 090 add +2.00", os=OS).status_code == 201
    now = last()
    before = page(c, h, eid)["content"]
    assert now["od"] == "+2.25 -0.50 x 090 add +2.00" and now["corrected"] == "corrected after signing" and not now["amended"]
    assert change(c, h, eid, withdrawn=True).status_code == 201
    gone = last()
    assert "withdrawn" in gone["corrected"] and gone["od"] == "+2.25 -0.50 x 090 add +2.00"               # the withdrawn numbers themselves, not the mistyped ones of the note
    assert change(c, h, eid, od=OD, os=OS).status_code == 201
    assert before["glasses"]["eyes"][0][1] == "+2.25" and page(c, h, eid)["content"]["glasses"]["eyes"][0][1] == "-2.25"


def test_an_older_one_does_not_come_back_when_glasses_were_measured_again(env, h):
    c = env["client"]
    old, pid = signed(c, h)
    new, _ = signed(c, h, pid=pid)
    p = page(c, h, old)
    assert p["content"]["glasses"]["state"] == "newer" and p["content"]["glasses"]["visit"] == new and standing(c, h, old)["state"] == "newer"
    assert change(c, h, new, withdrawn=True).status_code == 201
    p = page(c, h, old)
    assert p["content"]["glasses"]["state"] == "again" and any("measured again" in t for t in p["tell"])
    assert change(c, h, old, od=OD, os=OS, reason="still right").status_code == 201                              # the physician may say that it is right after all
    assert page(c, h, old)["content"]["glasses"]["state"] is None


def test_the_chart_says_that_one_is_held(env, h):
    c = env["client"]
    eid, pid = signed(c, h)
    held = lambda: c.get(f"/patients/{pid}", headers=h["provider"]).json()["prescriptions"][0]["standing"]["state"]
    assert held() is None
    assert c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "Eyes were swapped."}).status_code == 201
    assert held() == "held"


def test_an_older_or_expired_one_is_not_handed_out(env, h):
    c = env["client"]
    eid, pid = signed(c, h)
    with psycopg.connect(env["owner"]) as conn:
        conn.execute("SET session_replication_role = replica")
        conn.execute("UPDATE prescriptions SET expires_on = current_date - 1 WHERE encounter_id = %s", (eid,))
    p = page(c, h, eid)
    assert p["content"]["glasses"]["state"] == "expired" and any("expired on" in t for t in p["tell"])
    signed(c, h, pid=pid)
    p = page(c, h, eid)
    assert p["content"]["glasses"]["state"] == "newer" and any("newer glasses prescription" in t for t in p["tell"])


def test_a_paper_without_the_sheet_is_replaced_when_the_physician_says_still_right(env, h):
    """Printed while it was held: the patient went home without a prescription, and nobody was told when there was one after all."""
    c = env["client"]
    eid, pid = signed(c, h)
    assert c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "The right lens has a cataract too."}).status_code == 201
    printed(c, h, eid)
    assert not desk(env, pid)
    assert change(c, h, eid, od=OD, os=OS, reason="still right").status_code == 201
    assert len(desk(env, pid)) == 1 and page(c, h, eid)["printed"]["out_of_date"]


def test_a_newer_prescription_makes_no_paper_wrong(env, h):
    c = env["client"]
    eid, pid = signed(c, h)
    printed(c, h, eid)
    signed(c, h, pid=pid)
    assert not page(c, h, eid)["printed"]["out_of_date"] or page(c, h, eid)["content"]["newer_visit"]


# What the patient has heard so far (P = printed, T = the front desk was asked to tell them; B = of a later visit), what the prescription is now, and whether they have to hear of it. Numbers a, b; the row behind them 1, 2, 3.
@pytest.mark.parametrize("before, now, call", [
    ("P:a1", "a1", False), ("P:a1", "a2", False), ("P:a1", "b2", True), ("P:none", "a1", True), ("", "a1", False),
    ("P:a1", "held:b2", False), ("P:a1", "withdrawn:a2", True), ("P:none", "withdrawn:a2", False), ("P:a1", "newer:a1", False), ("P:a1", "newer:b2", True), ("P:a1", "expired:a1", False), ("P:a1", "again:a1", False),
    ("P:a1 T:b2", "b2", False), ("P:a1 T:b2", "b3", True), ("P:a1 T:b2 T:held:b2", "b3", True), ("P:a1 T:b2 T:held:b2", "withdrawn:b3", True), ("P:a1 T:b2 T:held:b2", "newer:b2", True), ("P:a1 T:b2 P:held:b2", "b3", True), ("P:a1 T:b2 P:b2", "b3", False), ("P:a1 T:b2", "a3", True),
    ("P:a1 T:held:a1", "a2", False), ("P:a1 T:withdrawn:a2", "withdrawn:a2", False), ("P:a1 T:withdrawn:a2", "a3", True), ("P:a1 T:withdrawn:a2 T:a3", "withdrawn:a3", True), ("P:a1 T:withdrawn:a2 T:a3", "a3", False),
    ("P:a1 T:newer:b2", "withdrawn:b2", True), ("P:a1 T:newer:b2", "b2", True), ("P:a1 B:a1", "a2", True), ("P:a1 B:held:a1", "a2", True), ("P:a1 P:newer:a1", "a2", True), ("P:a1 T:withdrawn:a2 T:a3 T:held:a3", "a4", True), ("P:a1 T:withdrawn:a2 T:a3 T:held:a3", "withdrawn:a4", True), ("P:a2 B:a1", "a2", True), ("P:a1 B:a1 P:a1", "a1", False), ("B:a1", "a2", True), ("P:again:a1", "withdrawn:a1", False)])
def test_who_has_to_hear_of_it(before, now, call):
    def sheet(t):
        state, _, n = t.rpartition(":")
        return None if n == "none" else {"state": state or None, "key": n[0], "rx": n[1]}
    said = [{"kind": "told" if k == "T" else "printed", "own": k != "B", "later": k == "B", "g": sheet(t)} for k, t in (x.split(":", 1) for x in before.split())]
    assert glasses.news(said, sheet(now)) is call


def test_numbers_that_were_corrected_or_withdrawn_stand_on_no_paper(env, h):
    """Not on the page of a later visit, not in a letter: the old numbers in the text of an amendment could be taken to an optician."""
    c = env["client"]
    eid, pid = signed(c, h, text=TEXT + " Letter to primary care.")
    later, _, _, body = new_visit(c, h, TEXT, pid=pid)
    assert sign_confirming(c, h["provider"], later, body).status_code == 200
    assert change(c, h, eid, od="-7.75 sphere", os=OS).status_code == 201 and change(c, h, eid, withdrawn=True).status_code == 201
    assert "7.75" not in str(page(c, h, later)["content"]) and "7.75" not in str(page(c, h, eid)["content"])
    letters = c.get(f"/encounters/{eid}", headers=h["provider"]).json()["letters"]
    assert letters and not any(l["ask"] for l in letters)                                      # a letter about the visit does not wait for a word about glasses
    assert all("7.75" not in c.get(f"/letters/{l['letter_id']}", headers=h["frontdesk"]).text for l in letters)


def test_an_answer_about_billing_codes_holds_it_too(env, h):
    """The physician's words there are free text: "The refraction was of the other patient" was no reason to stop before."""
    c = env["client"]
    eid, _ = signed(c, h)
    clinic, doctor = owner_rows(env, "SELECT clinic_id, provider_id FROM encounters WHERE encounter_id = %s", eid)[0].values()
    with psycopg.connect(env["owner"]) as conn:
        conn.execute("SET session_replication_role = replica")
        conn.execute("INSERT INTO notes (clinic_id, encounter_id, version, kind, content, created_by) SELECT %s, %s, max(version) + 1, 'amendment', '{\"text\": \"x\", \"billing_codes\": []}', %s FROM notes WHERE encounter_id = %s", (clinic, eid, doctor, eid))
    assert page(c, h, eid)["content"]["glasses"]["state"] == "held"


def test_the_question_ends_when_glasses_are_measured_again(env, h):
    c = env["client"]
    eid, pid, body = ready(c, h)
    assert sign_confirming(c, h["provider"], eid, body).status_code == 200
    asks = lambda: any("did not say whether a prescription" in t for t in page(c, h, eid)["tell"])
    assert asks()
    signed(c, h, pid=pid)
    assert not asks()


def test_a_year_after_the_exam_it_is_not_written_any_more(env, h):
    c = env["client"]
    eid, _ = signed(c, h)
    with psycopg.connect(env["owner"]) as conn:
        conn.execute("SET session_replication_role = replica")
        conn.execute("UPDATE encounters SET date_of_service = current_date - 366 WHERE encounter_id = %s", (eid,))
    r = change(c, h, eid, od=OD, os=OS)
    assert r.status_code == 409 and "measure again" in r.json()["detail"]
    assert change(c, h, eid, withdrawn=True).status_code == 201                               # taking it back is always possible


def test_every_contact_lens_prescription_stays_on_the_chart(env, h):
    c = env["client"]
    eid, pid, body = ready(c, h)
    lens = {"sph": -2, "bc": 8.6, "dia": 14.2}
    for brand in ("Daily", "Monthly"):
        assert c.post(f"/encounters/{eid}/prescriptions", headers=h["provider"], json={"kind": "contacts", "od": {**lens, "brand": brand}, "os": lens}).status_code == 201
    chart = c.get(f"/patients/{pid}", headers=h["provider"]).json()["prescriptions"]
    assert sorted(r["od"]["brand"] for r in chart) == ["Daily", "Monthly"]


def test_a_correction_and_the_billing_worker_at_the_same_moment(env, h):
    """The worker held the claim and wanted the visit, the correction held the visit and wanted the claim: one of the two failed."""
    from app import worker
    c = env["client"]
    for _ in range(6):
        eid, _ = signed(c, h)
        claims = [str(r["claim_id"]) for r in owner_rows(env, "SELECT claim_id FROM billing_claims WHERE encounter_id = %s", eid)]
        with ThreadPoolExecutor(4) as pool:
            sent = [pool.submit(worker.process, str(owner_rows(env, "SELECT clinic_id FROM encounters WHERE encounter_id = %s", eid)[0]["clinic_id"]), x) for x in claims]
            notes = [pool.submit(c.post, f"/encounters/{eid}/amend", headers=h["provider"], json={"text": f"Addition {i}."}) for i in range(2)]
        assert [n.result().status_code for n in notes] == [201, 201]
        [s.result() for s in sent]


def close_desk(env, c, h, pid):
    for t in desk(env, pid):
        assert c.post(f"/tasks/{t['task_id']}/done", headers=h["frontdesk"], json={"resolution": "Told them on the phone."}).status_code == 200


def test_a_withdrawal_reaches_the_patient_who_has_the_paper(env, h):
    """Held in between, and that call was closed: the patient still has the sheet at home."""
    c = env["client"]
    eid, pid = signed(c, h)
    printed(c, h, eid)
    assert c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "The right lens has a cataract too."}).status_code == 201
    close_desk(env, c, h, pid)
    printed(c, h, eid)                                                                         # without the sheet: it takes nothing back
    assert change(c, h, eid, withdrawn=True).status_code == 201
    assert len(desk(env, pid)) == 1 and page(c, h, eid)["printed"]["out_of_date"]
    close_desk(env, c, h, pid)
    assert change(c, h, eid, od=OD, os=OS).status_code == 201 and len(desk(env, pid)) == 1      # told not to use it, and now they may: news again


def test_still_right_about_the_paper_they_have_is_no_call(env, h):
    c = env["client"]
    eid, pid = signed(c, h)
    printed(c, h, eid)
    assert c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "No letter to PCP."}).status_code == 201
    assert not desk(env, pid) and not page(c, h, eid)["printed"]["out_of_date"]
    assert change(c, h, eid, od=OD, os=OS, reason="still right").status_code == 201
    assert not desk(env, pid) and not page(c, h, eid)["printed"]["out_of_date"]


def test_the_call_names_the_page_with_the_glasses(env, h):
    """The newer page had another change, and the one task spoke of that page alone."""
    c = env["client"]
    a, pid = signed(c, h)
    printed(c, h, a)
    b, _, _, body = new_visit(c, h, TEXT, pid=pid)
    assert sign_confirming(c, h["provider"], b, body).status_code == 200
    printed(c, h, b)
    new_visit(c, h, TEXT, pid=pid)                                                             # here again today: nothing is looked at
    assert c.post(f"/patients/{pid}/medications", headers=h["provider"], json={"name": "Timolol 0.5%", "sig": "twice a day", "eye": "OU"}).status_code == 201 and not desk(env, pid)
    assert change(c, h, a, od="-3.00 sphere", os=OS).status_code == 201
    [t] = desk(env, pid)
    assert str(t["encounter_id"]) == a and t["detail"].count("page of the visit on") == 2


def test_numbers_in_the_plan_do_not_count_after_a_correction(env, h):
    c = env["client"]
    eid, _ = signed(c, h, text="Lens OS 2+ nuclear sclerosis. Assessment: cataract OS. Plan: new glasses OD -2.25 -0.50 x 090, OS -1.75. Letter to primary care. Return in 1 year.")
    p = page(c, h, eid)
    assert "-2.25" in p["content"]["plan"] and not p["content"]["glasses"]["moved"]
    [l] = c.get(f"/encounters/{eid}", headers=h["provider"]).json()["letters"]
    read = lambda: c.get(f"/letters/{l['letter_id']}", headers=h["frontdesk"]).text
    assert "no longer count" not in read()
    assert change(c, h, eid, od="-7.75 sphere", os=OS).status_code == 201
    p = page(c, h, eid)
    assert p["content"]["glasses"]["moved"] and any("only the prescription sheet counts" in t for t in p["tell"]) and "7.75" not in str(p["content"]["corrections"])
    assert "no longer count" in read() and "7.75" not in read()


@pytest.mark.parametrize("text, powers", [("New glasses OD -2.25", True), ("minus 2 both eyes", True), ("plano", True), ("OD-2.25-0.50x090, OS-1.75", True), ("right 2.25 myopic", True), ("minus two and a quarter", True), ("OD -2 sphere", True), ("-2.5 both eyes", True), ("Return in 1-2 weeks.", False), ("Continue latanoprost at bedtime.", False),
                                          ("Continue latanoprost plus timolol 0.25%.", False), ("VF MD -4.5 dB", False), ("VF MD -4.25 dB, target 18", False), ("Avastin 1.25 mg OD", False), ("return in 3-4 months", False), ("glare 20/40-2", False)])
def test_words_that_may_be_a_power(text, powers):
    assert bool(glasses.POWERS.search(text)) is powers


def test_an_older_one_with_a_cylinder_of_zero_can_be_withdrawn(env, h):
    c = env["client"]
    eid, _, body = ready(c, h)
    assert sign_confirming(c, h["provider"], eid, {**body, "glasses": {"od": OD, "os": OS, "on": False}}).status_code == 200
    with psycopg.connect(env["owner"]) as conn:
        conn.execute("SET session_replication_role = replica")
        conn.execute("INSERT INTO prescriptions (clinic_id, encounter_id, kind, od, os, expires_on) SELECT clinic_id, encounter_id, 'glasses', '{\"sph\": -2, \"cyl\": 0.0}', '{\"sph\": 0, \"cyl\": 0.0}', current_date + 400 FROM encounters WHERE encounter_id = %s", (eid,))
    assert change(c, h, eid, withdrawn=True).status_code == 201 and standing(c, h, eid)["state"] == "withdrawn"


def test_a_signed_wording_from_before_a_rule_does_not_break_it(env, h):
    c = env["client"]
    eid, pid = signed(c, h)
    with psycopg.connect(env["owner"]) as conn:
        conn.execute("SET session_replication_role = replica")
        conn.execute("UPDATE clinical_findings SET refraction_os = 'balance add +2.00' WHERE encounter_id = %s", (eid,))
    assert change(c, h, eid, od=OD, os="balance").status_code == 201 and page(c, h, eid)["content"]["glasses"]["moved"]
    last = c.get(f"/encounters/{new_visit(c, h, TEXT, pid=pid)[0]}", headers=h["provider"]).json()["context"]["last_refraction"]
    assert last["os"] == "balance"


def test_none_needed_can_be_said_later(env, h):
    c = env["client"]
    eid, _, body = ready(c, h)
    assert sign_confirming(c, h["provider"], eid, body).status_code == 200
    assert any("did not say whether" in t for t in page(c, h, eid)["tell"])
    assert change(c, h, eid, withdrawn=True, reason="none needed").status_code == 201
    p = page(c, h, eid)
    assert not any("lasses" in t for t in p["tell"]) and not p["content"]["corrections"] and not rows(env, eid)
    assert change(c, h, eid, withdrawn=True, reason="none needed").status_code == 409
    assert change(c, h, eid, od=OD, os=OS, reason="needed after all").status_code == 201 and page(c, h, eid)["content"]["glasses"]["state"] is None


def test_the_database_never_takes_one_of_an_open_visit_for_signed(env, h):
    c = env["client"]
    eid, _, body = ready(c, h)
    clinic, doctor = owner_rows(env, "SELECT clinic_id, provider_id FROM encounters WHERE encounter_id = %s", eid)[0].values()
    with psycopg.connect(env["owner"]) as conn:
        conn.execute("SELECT set_config('app.user_id', %s, true)", (str(doctor),))
        conn.execute("INSERT INTO prescriptions (clinic_id, encounter_id, kind, od, os, expires_on, written_by) VALUES (%s, %s, 'glasses', '{\"sph\": 9}', '{\"sph\": 9}', current_date + 30, %s)", (clinic, eid, doctor))
    assert sign_confirming(c, h["provider"], eid, {**body, "glasses": {"od": OD, "os": OS, "on": False}}).status_code == 200
    assert page(c, h, eid)["content"]["glasses"]["state"] == "unsigned"


def test_a_glasses_correction_asks_nobody_about_the_drug(env, h):
    from app import charges
    c = env["client"]
    eid, _ = signed(c, h)
    assert change(c, h, eid, od="-3.00 sphere", os=OS).status_code == 201
    with psycopg.connect(env["owner"], row_factory=psycopg.rows.dict_row) as conn:
        assert charges._amendments(conn, eid) == []


@pytest.mark.parametrize("between", ["closed", "printed"])
def test_still_right_after_a_call_that_had_no_sheet_to_give(env, h, between):
    """Corrected, then held: the desk opened a page without a sheet, phoned and closed the task. The patient still has the old numbers."""
    c = env["client"]
    eid, pid = signed(c, h)
    printed(c, h, eid)
    assert change(c, h, eid, od="-3.00 sphere", os=OS).status_code == 201 and len(desk(env, pid)) == 1
    assert c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "No letter to PCP."}).status_code == 201
    if between == "printed":
        printed(c, h, eid)
    close_desk(env, c, h, pid)
    assert change(c, h, eid, od="-3.00 sphere", os=OS, reason="still right").status_code == 201
    assert len(desk(env, pid)) == 1
    printed(c, h, eid)
    close_desk(env, c, h, pid)
    assert c.post(f"/patients/{pid}/medications", headers=h["provider"], json={"name": "Vitamin D"}).status_code == 201 and not desk(env, pid)      # they have it now


def test_written_after_a_page_without_it_then_held(env, h):
    c = env["client"]
    eid, pid, body = ready(c, h)
    assert sign_confirming(c, h["provider"], eid, body).status_code == 200
    printed(c, h, eid)
    assert change(c, h, eid, od=OD, os=OS).status_code == 201 and len(desk(env, pid)) == 1
    assert c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "No letter to PCP."}).status_code == 201
    close_desk(env, c, h, pid)
    assert change(c, h, eid, od=OD, os=OS, reason="still right").status_code == 201 and len(desk(env, pid)) == 1


def test_an_older_one_that_was_corrected_beside_a_newer_one(env, h):
    """The patient has the older paper with wrong numbers; the newer one was never printed. And the older one counts again when the newer one is withdrawn and it is confirmed."""
    c = env["client"]
    a, pid = signed(c, h)
    printed(c, h, a)
    b, _ = signed(c, h, pid=pid)
    assert change(c, h, a, od="-3.00 sphere", os=OS).status_code == 201
    assert len(desk(env, pid)) == 1 and page(c, h, a)["printed"]["out_of_date"]
    close_desk(env, c, h, pid)
    assert change(c, h, b, withdrawn=True).status_code == 201                                  # corrected after b was signed: a counts again, with numbers they never had
    [t] = desk(env, pid)
    assert str(t["encounter_id"]) == a


def test_an_ordinary_correction_that_names_other_numbers(env, h):
    c = env["client"]
    eid, _ = signed(c, h, text=TEXT + " Letter to primary care.")
    assert c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "Glasses right eye should be -2.75."}).status_code == 201
    assert change(c, h, eid, od="-3.25 sphere add +2.00", os=OS).status_code == 201
    p = page(c, h, eid)
    assert p["content"]["glasses"]["moved"] and any("only the prescription sheet counts" in t for t in p["tell"])
    [l] = [x for x in c.get(f"/encounters/{eid}", headers=h["provider"]).json()["letters"]]
    assert "no longer count" in c.get(f"/letters/{l['letter_id']}", headers=h["frontdesk"]).text


def test_the_same_numbers_with_a_cylinder_of_zero_are_no_change(env, h):
    c = env["client"]
    eid, _, body = ready(c, h, lines=("-2.00 sphere", "-1.00 sphere"))
    with psycopg.connect(env["owner"]) as conn:
        conn.execute("SET session_replication_role = replica")
        conn.execute("INSERT INTO prescriptions (clinic_id, encounter_id, kind, od, os, expires_on) SELECT clinic_id, encounter_id, 'glasses', '{\"sph\": -2.0, \"cyl\": 0.0}', '{\"sph\": -1.0, \"cyl\": 0.0}', current_date + 300 FROM encounters WHERE encounter_id = %s", (eid,))
    assert sign_confirming(c, h["provider"], eid, {**body, "glasses": {"od": "-2.00 sphere", "os": "-1.00 sphere", "on": None}}).status_code == 200
    n = lambda: len(owner_rows(env, "SELECT 1 FROM notes WHERE encounter_id = %s", eid))
    before = n()
    assert change(c, h, eid, od="-2.00 sphere", os="-1.00 sphere", reason="still right").status_code == 201
    assert n() == before and not page(c, h, eid)["content"]["glasses"]["moved"]


def test_a_word_about_glasses_marks_no_other_number_as_corrected(env, h):
    c = env["client"]
    eid, pid, body = ready(c, h, tech={"iop_od": 18, "iop_os": 17})
    assert sign_confirming(c, h["provider"], eid, body).status_code == 200
    assert change(c, h, eid, withdrawn=True, reason="none needed").status_code == 201
    ctx = c.get(f"/encounters/{new_visit(c, h, TEXT, pid=pid)[0]}", headers=h["provider"]).json()["context"]
    assert not ctx["trend"][0]["amended"] and ctx["previous"][0]["amendments"] and not ctx["last_refraction"]["amended"]


def test_told_not_to_use_it_and_it_counts_again(env, h):
    c = env["client"]
    eid, pid = signed(c, h)
    printed(c, h, eid)
    assert change(c, h, eid, withdrawn=True).status_code == 201
    close_desk(env, c, h, pid)                                       # "do not use it"
    assert change(c, h, eid, od=OD, os=OS).status_code == 201
    assert desk(env, pid) and page(c, h, eid)["printed"]["out_of_date"]      # the same numbers as on the paper, but the patient believes they do not count
    assert c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "It was withdrawn by mistake."}).status_code == 201
    close_desk(env, c, h, pid)                                       # held: there was nothing to tell
    assert change(c, h, eid, od=OD, os=OS).status_code == 201 and desk(env, pid)


def test_the_older_glasses_count_again_a_second_time(env, h):
    c = env["client"]
    first, pid = signed(c, h)
    printed(c, h, first)
    second, _ = signed(c, h, pid=pid)
    printed(c, h, second)
    assert change(c, h, second, withdrawn=True).status_code == 201
    assert change(c, h, first, od=OD, os=OS).status_code == 201
    printed(c, h, first)
    assert change(c, h, second, od="-3.25 sphere", os=OS).status_code == 201
    printed(c, h, second)
    close_desk(env, c, h, pid)
    assert change(c, h, second, withdrawn=True).status_code == 201
    assert desk(env, pid)[0]["detail"].count("visit on") == 2        # both pages: the one that does not count any more and the one that does again
