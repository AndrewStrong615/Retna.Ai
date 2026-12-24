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
    assert page(c, h, eid)["content"]["glasses"] is None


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
    assert p["content"]["glasses"]["state"] == "held" and any("Still right" in t for t in p["tell"]) and c.get(f"/encounters/{eid}", headers=h["provider"]).json()["glasses_held"]
    n = len(owner_rows(env, "SELECT 1 FROM notes WHERE encounter_id = %s", eid))
    assert change(c, h, eid, od=OD, os=OS, reason="still right").status_code == 201
    assert page(c, h, eid)["content"]["glasses"]["state"] is None and len(owner_rows(env, "SELECT 1 FROM notes WHERE encounter_id = %s", eid)) == n      # confirmed: nothing new in the note
    assert not c.get(f"/encounters/{eid}", headers=h["provider"]).json()["glasses_held"]


def test_a_correction_is_a_new_row_an_amendment_and_a_call_to_the_patient(env, h):
    c = env["client"]
    eid, pid = signed(c, h)
    v = page(c, h, eid)["content"]["version"]
    assert c.post(f"/encounters/{eid}/summary/printed", headers=h["frontdesk"], json={"version": v}).status_code == 201
    assert change(c, h, eid, od="-2.75 -0.50 x 090 add +2.00", os=OS).status_code == 201
    old, new = rows(env, eid)
    assert old["od"]["sph"] == -2.25 and new["od"]["sph"] == -2.75 and new["reason"] == "mistyped"
    p = page(c, h, eid)
    assert p["content"]["glasses"]["eyes"][0][1] == "-2.75" and p["content"]["glasses"]["corrected"] and p["printed"]["out_of_date"]
    assert [x["text"] for x in p["content"]["corrections"]] == [f"Glasses prescription: right eye -2.75 -0.50 x 090 add +2.00, left eye {OS}."]
    assert owner_rows(env, "SELECT 1 FROM tasks WHERE patient_id = %s AND title LIKE 'Take-home page is out of date%%' AND status = 'open'", pid)
    assert len(c.get(f"/patients/{pid}", headers=h["provider"]).json()["prescriptions"]) == 1                    # the chart shows the one that counts
    assert change(c, h, eid, withdrawn=True, reason="wrong patient's numbers").status_code == 201
    p = page(c, h, eid)
    assert p["content"]["glasses"] is None and any("withdrawn" in t for t in p["tell"])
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
    for od, days in (("{}", 30), ('{"cyl": -1}', 30), ('{"sph": 1}', 900)):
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
    assert now["od"] == "+2.25 -0.50 x 090 add +2.00" and now["corrected"] == "corrected after signing" and not now["amended"]
    assert change(c, h, eid, withdrawn=True).status_code == 201
    assert "withdrawn" in last()["corrected"]
    assert change(c, h, eid, od=OD, os=OS).status_code == 201
    assert page(c, h, eid)["content"]["corrections"][-1]["text"].startswith("New glasses prescription: ")


def test_an_older_one_does_not_come_back_when_glasses_were_measured_again(env, h):
    c = env["client"]
    old, pid = signed(c, h)
    new, _ = signed(c, h, pid=pid)
    assert page(c, h, old)["content"]["glasses"]["state"] == "newer"
    assert change(c, h, new, withdrawn=True).status_code == 201
    p = page(c, h, old)
    assert p["content"]["glasses"]["state"] == "again" and any("measured again" in t for t in p["tell"])
    assert change(c, h, old, od=OD, os=OS, reason="still right").status_code == 201                              # the physician may say that it is right after all
    assert page(c, h, old)["content"]["glasses"]["state"] is None


def test_the_chart_says_that_one_is_held(env, h):
    c = env["client"]
    eid, pid = signed(c, h)
    held = lambda: c.get(f"/patients/{pid}", headers=h["provider"]).json()["prescriptions"][0]["held"]
    assert held() is False
    assert c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "Eyes were swapped."}).status_code == 201
    assert held() is True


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
