"""A page on weak wireless asks a read again by itself (web/lib/api.ts). That must change nothing, and it is one look at the chart, not two."""
import re
from pathlib import Path

from app import audit
from tests.test_chart_access import heads, owner, patient, report, visit
from tests.test_imaging import png, study, up
from tests.test_phase1 import env  # noqa: F401  (env is a fixture)

API_TS = Path(__file__).parents[2] / "web" / "lib" / "api.ts"


def everything(env):  # noqa: F811
    """One hash per table: whatever a request writes shows, the access log apart."""
    tables = [t for t, in owner(env, "SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tablename <> 'audit_logs'")]
    return {t: owner(env, f'SELECT md5(coalesce(string_agg(x::text, chr(10) ORDER BY x::text), \'\')) FROM "{t}" x')[0][0] for t in tables}


def test_what_the_page_asks_again_only_looks_something_up(env, tmp_path):  # noqa: F811
    """The POST routes that web/lib/api.ts treats as reads (LOOKS_UP). A route added there needs its example here."""
    from app import storage
    c, pid = env["client"], patient(env, "Ada")
    doc, tech, desk = heads(env, "provider", "technician", "frontdesk")
    eid = visit(env, pid)
    assert c.post(f"/patients/{pid}/allergies", headers=tech, json={"substance": "sulfa"}).status_code in (200, 201)
    assert c.post(f"/encounters/{eid}/process", headers=doc, json={"transcript": "Cornea OD clear. Assessment: dry eye. Plan: return 4 weeks."}).status_code == 200
    plan = c.post("/own-plans", headers=doc, json={"encounter_id": eid, "name": "lids", "rows": [{"list": "plan", "text": "Lid scrubs."}]}).json()["plan_id"]
    storage.use(storage.LocalStorage(tmp_path))
    try:
        r = up(c, {"technician": tech, "provider": doc}, study(c, {"technician": tech, "provider": doc}, pid)["study_id"], png(1), "image/png", eye="OD")
        assert r.status_code == 201, r.text
        iid = owner(env, "SELECT instance_id FROM imaging_instances")[0][0]
        meds = [{"name": "acetazolamide", "eye": "NA", "sig": "250 mg twice a day"}]
        asked = [(desk, "/patients/search", {"q": "Ada"}), (doc, "/diagnosis-codes", {"assessment": "dry eye both eyes"}), (doc, f"/imaging/instances/{iid}/links", None),
                 (desk, f"/patients/{pid}/calls/check", {"said": "severe pain right eye"}), (doc, f"/encounters/{eid}/check-meds", {"medications": meds}),
                 (doc, f"/encounters/{eid}/medication-list", {"medications": meds}), (tech, f"/encounters/{eid}/urgent-check", {"iop_od": 60}),
                 (doc, f"/encounters/{eid}/listen", {"transcript": "No known allergies. Start acetazolamide 250 mg twice a day."}),
                 (doc, f"/encounters/{eid}/told", {"words": "Order an OCT macula right eye."}),
                 (doc, f"/encounters/{eid}/whose", {"text": "This is Mrs. Garcia, 45 years old."}),
                 (doc, f"/encounters/{eid}/move-words", {"text": "This is Mrs. Garcia, 45 years old."}),
                 (doc, f"/encounters/{eid}/fact", {"words": "He is allergic to brimonidine."}),
                 (doc, f"/encounters/{eid}/said-meds", {"transcript": "He stopped the latanoprost. He takes tamsulosin."}),
                 (doc, f"/encounters/{eid}/keep-plan", {"plan_text": "Lid scrubs."}),
                 (doc, f"/encounters/{eid}/use-plan", {"plan_id": plan, "plan_text": "Lid scrubs."}),
                 (doc, f"/encounters/{eid}/correct", {"words": "Cancel the OCT.", "note": {"findings": {"plan_text": "Order OCT macula right eye."}, "billing": {"visit_code": {"code": "99213", "description": "", "modifiers": []}, "procedures": [], "diagnostics": [], "icd10_codes": [], "ncci_flags": []}}}),
                 (doc, f"/encounters/{eid}/look-up", {"question": "is she allergic to sulfa?"}),
                 (doc, f"/patients/{pid}/look-up", {"question": "is she allergic to sulfa?"})]
        looks_up = re.search(r"const LOOKS_UP = /\^(.+)\$/;", API_TS.read_text())[1].replace("\\/", "/")
        routes = re.search(r"\((.*)\)$", looks_up)[1]
        assert routes.count("|") + 1 == len(asked)      # as many as there are examples
        assert all(re.fullmatch(looks_up, path) for _, path, _ in asked)
        for who, path, body in asked:
            before = everything(env)
            r = c.post(path, headers=who, json=body)
            assert r.status_code == 200, (path, r.text)
            assert everything(env) == before, path
    finally:
        storage.use(None)


NUMBER = "00112233445566aa"


def move(env, minutes):  # noqa: F811
    """The reads logged so far happened earlier (the log itself refuses that, even to its owner)."""
    owner(env, "ALTER TABLE audit_logs DISABLE TRIGGER USER; "
               f"UPDATE audit_logs SET timestamp = timestamp - interval '{float(minutes)} minutes' WHERE action = 'READ'; ALTER TABLE audit_logs ENABLE TRIGGER USER")


def test_a_read_asked_again_is_one_look_at_the_chart(env):  # noqa: F811
    c, pid = env["client"], patient(env, "Ada")
    desk = heads(env, "frontdesk")[0]
    look = lambda number=None, **h: c.get(f"/patients/{pid}", headers={**desk, **({audit.READ_HEADER: number} if number else {}), **h})      # noqa: E731
    opened = lambda: report(env, pid)["frontdesk"]["opened"]      # noqa: E731
    logged = lambda: owner(env, "SELECT count(*) FROM audit_logs WHERE action = 'READ' AND record_id = %s", (pid,))[0][0]      # noqa: E731
    was, n = opened(), logged()
    assert look(NUMBER).status_code == 200
    move(env, 1)                                         # its answer was lost, and the second try falls into the next minute
    look(NUMBER)
    assert logged() == n + 2                             # both stay on file
    assert opened() == was + 1
    move(env, 3)                                         # the same number long afterwards is no second try: nobody can hide a look behind an old number
    look(NUMBER)
    assert opened() == was + 2
    move(env, 3)
    look("0123456789abcdef")                             # another look
    assert opened() == was + 3
    move(env, 3)
    look()                                               # and one of an app that sends no number
    assert opened() == was + 4


def test_a_number_that_is_none_is_not_kept(env):  # noqa: F811
    c, pid = env["client"], patient(env, "Ben")
    desk = heads(env, "frontdesk")[0]
    numbers = lambda: owner(env, "SELECT detail->>'number' FROM audit_logs WHERE detail ? 'number' AND record_id = %s", (pid,))      # noqa: E731
    for x in ("Ben Synthetic", "'; DROP TABLE x", NUMBER + "0", NUMBER.upper()):
        assert c.get(f"/patients/{pid}", headers={**desk, audit.READ_HEADER: x}).status_code == 200
    assert numbers() == []
    c.get(f"/patients/{pid}", headers={**desk, audit.READ_HEADER: NUMBER})
    assert numbers() == [(NUMBER,)]


def test_one_number_of_two_people_is_two_looks(env):  # noqa: F811
    c, pid = env["client"], patient(env, "Eve")
    desk, tech = heads(env, "frontdesk", "technician")
    for h in (desk, tech):
        c.get(f"/patients/{pid}", headers={**h, audit.READ_HEADER: NUMBER})
        move(env, 1)
    got = report(env, pid)
    assert (got["frontdesk"]["opened"], got["technician"]["opened"]) == (1, 1)
