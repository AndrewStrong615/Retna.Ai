"""Correcting a claim after signing (app/claims.py, migration 017): the corrected claim is a new row, the old one and the
signed note never change, the 837 says what it replaces, and codes the physician never signed wait for their confirmation.
Synthetic patients, stub clearinghouse, real PostgreSQL."""
import threading

import psycopg
import pytest

from app import clearinghouse, config, worker
from tests.test_claim_outbox import claim_row
from tests.test_integrity import CountingHouse, clean_claim, code, h, new_visit, owner_rows, queue, sign  # noqa: F401
from tests.test_migrations import fresh_db, privileges, schema
from tests.test_phase1 import env, login, pytestmark  # noqa: F401

DX = {"code": "H25.12", "description": "", "eye": "OS"}
INJECTION = "Macula OS subretinal fluid. Eylea injection OS. Assessment: wet AMD OS. Plan: return 4 weeks."


def body_of(claim, **changes):
    """What the correction form sends: the services without their charge; the drug lines stay with the claim."""
    body = {"reason": "coding error", "cpt_codes": claim["cpt_codes"], "icd10_codes": claim["icd10_codes"], **changes}
    return {**body, "cpt_codes": [{k: v for k, v in x.items() if k != "charge"} for x in body["cpt_codes"] if "drug" not in x]}


def correct(env, h, cid, **body):
    return env["client"].post(f"/claims/{cid}/correct", headers=h["biller"], json=body)


def approve(env, h, cid, drug="a sample"):
    """These visits do not say which drug was injected, and the claim waits for that answer (test_clean_claims.py): here it is always a sample."""
    for d in env["client"].get(f"/claims/{cid}", headers=h["biller"]).json().get("drugs", []) if drug else []:
        if not d["lines"] and not d["not_billed"]:
            env["client"].post(f"/claims/{cid}/drug", headers=h["biller"], json={"drug": d["drug"], "not_billed": drug})
    return env["client"].post(f"/claims/{cid}/approve", headers=h["biller"])


def finish(env, h, claim, tmp_path, *, to):
    """Take a clean claim to the wanted end state through the real worker and remittance."""
    cid = claim["claim_id"]
    res = clearinghouse.Result("rejected", "R1", "stub: bad code", ack_277ca="A7:453") if to == "rejected" else None
    assert worker.process(claim["clinic_id"], cid, CountingHouse(tmp_path, res, fail=to == "error")) == \
        {"rejected": "rejected", "error": "error"}.get(to, "accepted")
    if to in ("paid", "denied"):
        assert env["client"].post(f"/claims/{cid}/remit", headers=h["biller"]).json()["clearinghouse_status"] == to
    return claim_row(env, cid)


def segments(tmp_path, cid):
    return [s.split("*") for s in (tmp_path / f"{cid}.837").read_text().rstrip("~").split("~")]


def send(env, h, claim, tmp_path):
    assert approve(env, h, claim["claim_id"]).status_code == 200
    assert worker.process(claim["clinic_id"], claim["claim_id"], CountingHouse(tmp_path)) == "accepted"
    return segments(tmp_path, claim["claim_id"])


def signed_state(env, eid):
    return [owner_rows(env, f"SELECT * FROM {t} WHERE encounter_id = %s ORDER BY 1", eid) for t in ("notes", "clinical_findings")]


def test_a_rejected_claim_is_corrected_and_sent_as_a_new_original(env, h, tmp_path):
    eid, claim = clean_claim(env, h)
    old = finish(env, h, claim, tmp_path, to="rejected")
    before = signed_state(env, eid)
    r = correct(env, h, old["claim_id"], **body_of(claim, cpt_codes=[code(claim["cpt_codes"][0]["code"], ["24"])]))
    assert r.status_code == 201, r.text
    new = r.json()
    assert new["clearinghouse_status"] == "review" and new["replaces_claim_id"] == str(old["claim_id"])
    assert (new["frequency_code"], new["original_ref"], new["waiting_for_confirmation"]) == ("1", None, [])
    # nothing is sent until a person approves it; the old row differs only by the time it was replaced
    assert worker.process(new["clinic_id"], new["claim_id"], CountingHouse(tmp_path)) is None
    kept = claim_row(env, old["claim_id"])
    assert kept.pop("superseded_at") and {k: v for k, v in old.items() if k != "superseded_at"} == kept
    segs = send(env, h, new, tmp_path)
    clm = next(s for s in segs if s[0] == "CLM")
    assert clm[1] == new["claim_id"][:20] and clm[5] == "11:B:1" and not [s for s in segs if s[:2] == ["REF", "F8"]]
    assert next(s for s in segs if s[0] == "SV1")[1].endswith(":24")
    assert signed_state(env, eid) == before
    c = env["client"]
    listed = [x["claim_id"] for x in c.get("/claims", headers=h["biller"]).json() if x["encounter_id"] == eid]
    assert listed == [new["claim_id"]]                                       # the worklist shows the live one
    hist = c.get(f"/claims/{new['claim_id']}", headers=h["biller"]).json()["versions"]
    assert [v["claim_id"] for v in hist] == [str(old["claim_id"]), new["claim_id"]]
    assert hist[0]["ack_277ca"] == "A7:453" and hist[1]["correction_reason"] == "coding error" and hist[1]["corrected_by_name"]
    ev = owner_rows(env, "SELECT user_id, detail FROM audit_logs WHERE action = 'AMEND' AND record_id = %s", new["claim_id"])
    assert len(ev) == 1 and ev[0]["user_id"] and ev[0]["detail"]["replaces"] == str(old["claim_id"])
    open_ = owner_rows(env, "SELECT kind FROM tasks WHERE encounter_id = %s AND status = 'open' AND role = 'biller'", eid)
    assert open_ == []


def test_a_denied_claim_is_replaced_by_the_payers_number_with_its_prior_auth(env, h, tmp_path):
    c = env["client"]
    eid, pid, _, body = new_visit(c, h, INJECTION)
    claim = sign(c, h, eid, body).json()["claim"]
    if claim["clearinghouse_status"] == "review":
        assert approve(env, h, claim["claim_id"]).status_code == 200
    old = finish(env, h, claim, tmp_path, to="denied")
    assert old["denial_code"] == "CO-197" and old["payer_claim_number"]
    pa = c.post(f"/patients/{pid}/prior-auths", headers=h["biller"], json={"cpt_code": "67028", "drug": "Avastin", "eye": "OS"}).json()
    assert c.get(f"/claims/{old['claim_id']}", headers=h["biller"]).json()["auth_on_file"] == pa["auth_number"]
    new = correct(env, h, old["claim_id"], **body_of(claim, prior_auth_number=pa["auth_number"])).json()
    segs = send(env, h, new, tmp_path)
    ids = [s[0] for s in segs]
    at = ids.index("CLM")
    assert segs[at][5] == "11:B:7"
    assert segs[at + 1:at + 3] == [["REF", "G1", pa["auth_number"]], ["REF", "F8", old["payer_claim_number"]]]
    assert int(segs[ids.index("SE")][1]) == ids.index("SE") - ids.index("ST") + 1
    assert c.post(f"/claims/{new['claim_id']}/remit", headers=h["biller"]).json()["clearinghouse_status"] == "paid"
    assert claim_row(env, old["claim_id"])["denial_code"] == "CO-197"        # the denial is still on file


def test_an_authorization_for_the_other_eye_is_not_offered(env, h):
    c = env["client"]
    eid, pid, _, body = new_visit(c, h, INJECTION)
    c.post(f"/patients/{pid}/prior-auths", headers=h["biller"], json={"cpt_code": "67028", "drug": "Avastin", "eye": "OD"})
    claim = sign(c, h, eid, body).json()["claim"]
    assert claim["prior_auth_number"] is None
    from app.claims import auth_on_file
    with psycopg.connect(env["owner"], row_factory=psycopg.rows.dict_row) as conn:
        found = {m: auth_on_file(conn, pid, "2026-12-22", [code("67028", [m])]) for m in ("RT", "LT", "50")}
    assert found["RT"] and not found["LT"] and not found["50"]                # one eye's authorization is not for both
    owner_rows(env, "UPDATE billing_claims SET clearinghouse_status = 'review' WHERE claim_id = %s RETURNING 1", claim["claim_id"])
    new = correct(env, h, claim["claim_id"], **body_of(claim, prior_auth_number=found["RT"])).json()
    assert any("not the one on file" in r for r in new["review_reasons"])
    assert c.get(f"/claims/{claim['claim_id']}", headers=h["biller"]).json()["auth_on_file"] is None


def test_an_authorization_on_file_goes_out_with_the_first_claim(env, h):
    c = env["client"]
    eid, pid, _, body = new_visit(c, h, INJECTION)
    pa = c.post(f"/patients/{pid}/prior-auths", headers=h["biller"], json={"cpt_code": "67028", "drug": "Avastin", "eye": "OS"}).json()
    assert sign(c, h, eid, body).json()["claim"]["prior_auth_number"] == pa["auth_number"]


def test_a_paid_claim_can_be_replaced_and_a_chain_keeps_the_payers_number(env, h, tmp_path):
    eid, claim = clean_claim(env, h)
    old = finish(env, h, claim, tmp_path, to="paid")
    new = correct(env, h, old["claim_id"], **body_of(claim)).json()
    assert new["frequency_code"] == "7" and new["original_ref"] == old["payer_claim_number"]
    # the replacement is rejected on the way: the next one still replaces the claim the payer has
    assert approve(env, h, new["claim_id"]).status_code == 200
    rej = finish(env, h, new, tmp_path, to="rejected")
    third = correct(env, h, rej["claim_id"], **body_of(claim)).json()
    assert third["frequency_code"] == "7" and third["original_ref"] == old["payer_claim_number"]
    assert claim_row(env, old["claim_id"])["paid_amount"] is not None


def test_a_processed_claim_without_a_payer_number_asks_for_it(env, h, tmp_path):
    _, claim = clean_claim(env, h)
    cid = finish(env, h, claim, tmp_path, to="paid")["claim_id"]
    owner_rows(env, "UPDATE billing_claims SET payer_claim_number = NULL WHERE claim_id = %s RETURNING 1", cid)
    r = correct(env, h, cid, **body_of(claim))
    assert r.status_code == 422 and "payer's claim number" in r.text and claim_row(env, cid)["superseded_at"] is None
    assert correct(env, h, cid, **body_of(claim, payer_claim_number="ICN*1~")).status_code == 422
    assert correct(env, h, cid, **body_of(claim, payer_claim_number="ICN-1")).json()["original_ref"] == "ICN-1"


def test_a_failed_claim_needs_the_clearinghouse_checked_first(env, h, tmp_path):
    _, claim = clean_claim(env, h)
    cid = finish(env, h, claim, tmp_path, to="error")["claim_id"]
    r = correct(env, h, cid, **body_of(claim))
    assert r.status_code == 422 and "may have been received" in r.text
    v2 = correct(env, h, cid, **body_of(claim, payer_claim_number="WRONG1")).json()
    assert v2["original_ref"] == "WRONG1"                                     # a mistyped number can be taken back
    assert correct(env, h, v2["claim_id"], **body_of(claim)).status_code == 422
    v3 = correct(env, h, v2["claim_id"], **body_of(claim, not_on_file=True)).json()
    assert (v3["frequency_code"], v3["original_ref"]) == ("1", None)


def test_a_failed_replacement_is_checked_too(env, h, tmp_path):
    """Naming the ORIGINAL claim again does not say whether the failed replacement was received."""
    _, claim = clean_claim(env, h)
    old = finish(env, h, claim, tmp_path, to="paid")
    new = correct(env, h, old["claim_id"], **body_of(claim)).json()
    assert approve(env, h, new["claim_id"]).status_code == 200
    cid = finish(env, h, new, tmp_path, to="error")["claim_id"]
    assert correct(env, h, cid, **body_of(claim, payer_claim_number=old["payer_claim_number"])).status_code == 422
    third = correct(env, h, cid, **body_of(claim, not_on_file=True)).json()
    assert third["original_ref"] == old["payer_claim_number"]                 # the paid claim is still what it replaces


def test_a_claim_denied_and_resent_before_017_still_needs_the_payers_number(env, h, tmp_path):
    _, claim = clean_claim(env, h)
    cid = finish(env, h, claim, tmp_path, to="rejected")["claim_id"]
    owner_rows(env, "UPDATE billing_claims SET paid_amount = 0 WHERE claim_id = %s RETURNING 1", cid)   # all the old resubmit left
    r = correct(env, h, cid, **body_of(claim))
    assert r.status_code == 422 and "payer's claim number" in r.text
    assert env["client"].post(f"/claims/{cid}/resubmit", headers=h["biller"]).status_code == 409    # it would go out as an original
    assert env["client"].get(f"/claims/{cid}", headers=h["biller"]).json()["payer_processed"] is True


def test_codes_the_physician_never_signed_wait_for_an_amendment(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h, INJECTION)
    claim = sign(c, h, eid, body).json()["claim"]
    if claim["clearinghouse_status"] != "review":
        owner_rows(env, "UPDATE billing_claims SET clearinghouse_status = 'review' WHERE claim_id = %s RETURNING 1", claim["claim_id"])
    lines = [{**l, "modifiers": ["RT"]} if l["code"] == "67028" else l for l in claim["cpt_codes"]]   # the other eye
    new = correct(env, h, claim["claim_id"], **body_of(claim, cpt_codes=lines)).json()
    cid = new["claim_id"]
    assert new["waiting_for_confirmation"] == ["67028-RT"]
    r = approve(env, h, cid)
    assert r.status_code == 409 and "67028-RT" in r.text and claim_row(env, cid)["clearinghouse_status"] == "review"
    t = owner_rows(env, "SELECT * FROM tasks WHERE encounter_id = %s AND role = 'provider' AND status = 'open'", eid)
    assert len(t) == 1 and "67028-RT" in t[0]["detail"]
    row = next(x for x in c.get("/claims", headers=h["biller"]).json() if x["claim_id"] == cid)
    assert row["waiting_for_confirmation"] == ["67028-RT"] and row["can_answer"] is False        # the biller cannot
    mine = next(x for x in c.get("/claims", headers=h["provider"]).json() if x["claim_id"] == cid)
    assert mine["can_answer"] is True and mine["provider_name"] in t[0]["detail"]
    # words in a free-text amendment never count, whatever they say
    assert c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "Do not bill 67028-RT."}).status_code == 201
    assert approve(env, h, cid).status_code == 409
    say = lambda who="provider", **b: c.post(f"/claims/{cid}/answer", headers=h[who], json={
        "supported": True, "codes": ["67028-RT"], "text": "The injection was in the right eye.", **b})
    assert say("biller").status_code == 403 and say("admin").status_code == 403
    assert say(codes=["67028-LT"]).status_code == 409                         # not the codes that wait
    before = owner_rows(env, "SELECT * FROM notes WHERE encounter_id = %s ORDER BY version", eid)
    assert say(supported=False, text="No, left eye.").status_code == 201      # no: the biller hears it, the note is untouched
    assert owner_rows(env, "SELECT * FROM notes WHERE encounter_id = %s ORDER BY version", eid) == before
    assert approve(env, h, cid).status_code == 409
    assert "did not support 67028-RT: No, left eye." in claim_row(env, cid)["status_detail"]
    told = owner_rows(env, "SELECT title, detail FROM tasks WHERE encounter_id = %s AND status = 'open' AND kind = 'claim-review'", eid)
    assert len(told) == 1 and "did NOT support 67028-RT" in told[0]["title"] and "No, left eye." in told[0]["detail"]
    assert say().status_code == 201
    after = owner_rows(env, "SELECT * FROM notes WHERE encounter_id = %s ORDER BY version", eid)
    assert after[:-1] == before and after[-1]["kind"] == "amendment" and after[-1]["content"]["billing_codes"] == c.get(f"/claims/{cid}", headers=h["biller"]).json()["claim_codes"]
    assert say().status_code == 409                                           # answered already
    assert claim_row(env, cid)["clearinghouse_status"] == "review"            # confirming sends nothing
    assert approve(env, h, cid).status_code == 200
    assert not owner_rows(env, "SELECT 1 FROM tasks WHERE encounter_id = %s AND status = 'open' AND role IN ('biller', 'provider') "
                               "AND kind IN ('clinical', 'claim-review')", eid)


def test_a_confirmed_eye_replaces_the_signed_one(env, h):
    """The physician said "right, not left": neither both eyes nor the left again may be billed on that yes."""
    c = env["client"]
    eid, _, _, body = new_visit(c, h, INJECTION)
    claim = sign(c, h, eid, body).json()["claim"]
    owner_rows(env, "UPDATE billing_claims SET clearinghouse_status = 'review' WHERE claim_id = %s RETURNING 1", claim["claim_id"])
    left = next(l for l in claim["cpt_codes"] if l["code"] == "67028")
    right = {**left, "modifiers": ["RT"]}
    fix = lambda cid, *lines: correct(env, h, cid, **body_of(claim, cpt_codes=list(lines))).json()
    v = fix(claim["claim_id"], right)
    assert c.post(f"/claims/{v['claim_id']}/answer", headers=h["provider"], json={
        "supported": True, "codes": ["67028-RT"], "text": "It was the right eye, not the left."}).status_code == 201
    v = fix(v["claim_id"], right, left)
    assert v["waiting_for_confirmation"] == ["67028-LT"] and approve(env, h, v["claim_id"]).status_code == 409
    v = fix(v["claim_id"], left)
    assert v["waiting_for_confirmation"] == ["67028-LT"] and approve(env, h, v["claim_id"]).status_code == 409
    v = fix(v["claim_id"], right)
    assert v["waiting_for_confirmation"] == [] and approve(env, h, v["claim_id"]).status_code == 200


def test_dropping_or_repeating_lines(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h, INJECTION)
    claim = sign(c, h, eid, body).json()["claim"]
    owner_rows(env, "UPDATE billing_claims SET clearinghouse_status = 'review' WHERE claim_id = %s RETURNING 1", claim["claim_id"])
    inj = next(l for l in claim["cpt_codes"] if l["code"] == "67028")
    new = correct(env, h, claim["claim_id"], **body_of(claim, cpt_codes=[inj])).json()    # the visit is bundled: procedure only
    assert float(new["total_charges"]) == 110 and new["waiting_for_confirmation"] == []
    twice = correct(env, h, new["claim_id"], **body_of(claim, cpt_codes=[inj, inj])).json()
    assert twice["waiting_for_confirmation"] == ["67028-LT"]                     # signed once, billed twice
    assert c.post(f"/claims/{twice['claim_id']}/answer", headers=h["provider"], json={
        "supported": True, "codes": ["67028-LT"], "text": "Two injections."}).status_code == 201
    five = correct(env, h, twice["claim_id"], **body_of(claim, cpt_codes=[inj] * 5)).json()
    assert five["waiting_for_confirmation"] == ["67028-LT"] * 3               # two were confirmed, not five
    lid = correct(env, h, five["claim_id"], **body_of(claim, cpt_codes=[code("67820", ["E3"])])).json()
    assert lid["waiting_for_confirmation"] == ["67820-E3"]                    # the eyelid is part of the code


def test_bad_corrections_change_nothing(env, h, tmp_path):
    c = env["client"]
    eid, claim = clean_claim(env, h)
    cid = claim["claim_id"]
    for status in ("pending", "queued", "submitted", "accepted"):             # on its way, or with the payer
        owner_rows(env, "UPDATE billing_claims SET clearinghouse_status = %s WHERE claim_id = %s RETURNING 1", status, cid)
        assert correct(env, h, cid, **body_of(claim)).status_code == 409, status
        with psycopg.connect(env["owner"]) as conn, pytest.raises(psycopg.errors.CheckViolation, match="replaced yet"):
            conn.execute("UPDATE billing_claims SET superseded_at = now() WHERE claim_id = %s", (cid,))
    owner_rows(env, "UPDATE billing_claims SET clearinghouse_status = 'rejected' WHERE claim_id = %s RETURNING 1", cid)
    visit = claim["cpt_codes"][0]
    for bad in ({"reason": "  "}, {"cpt_codes": []}, {"icd10_codes": []}, {"cpt_codes": [code("9201~")]},
                {"cpt_codes": [visit, code("67028")]}, {"cpt_codes": [code("67028")]}, {"cpt_codes": [visit, code("92012")]},
                {"icd10_codes": [{**DX, "code": "BAD"}]}, {"total_charges": 1}, {"prior_auth_number": "A*B"}):
        assert correct(env, h, cid, **body_of(claim, **bad)).status_code == 422, bad
    other = login(c, "biller@other.example")
    assert c.get(f"/claims/{cid}", headers=other).status_code == 404
    assert c.post(f"/claims/{cid}/correct", headers=other, json=body_of(claim)).status_code == 404
    rows = owner_rows(env, "SELECT superseded_at FROM billing_claims WHERE encounter_id = %s", eid)
    assert rows == [{"superseded_at": None}]


def test_a_replaced_claim_is_frozen_and_never_sent(env, h, tmp_path):
    c = env["client"]
    eid, claim = clean_claim(env, h)
    cid = finish(env, h, claim, tmp_path, to="rejected")["claim_id"]
    new = correct(env, h, cid, **body_of(claim)).json()
    for path in ("approve", "resubmit", "remit"):
        assert c.post(f"/claims/{cid}/{path}", headers=h["biller"]).status_code == 409, path
    assert correct(env, h, cid, **body_of(claim)).status_code == 409
    for url in (config.DATABASE_URL, env["owner"]):
        for stmt in ("UPDATE billing_claims SET clearinghouse_status = 'pending' WHERE claim_id = %s",
                     "UPDATE billing_claims SET superseded_at = NULL WHERE claim_id = %s"):
            with psycopg.connect(url) as conn, pytest.raises(psycopg.errors.CheckViolation, match="replaced"):
                conn.execute("SELECT set_config('app.clinic_id', %s, false)", (claim["clinic_id"],))
                conn.execute(stmt, (cid,))
    for col in ("frequency_code = '7', original_ref = 'X'", "correction_reason = 'x'", "prior_auth_number = 'x'"):
        with psycopg.connect(env["owner"]) as conn, pytest.raises(psycopg.errors.CheckViolation, match="fixed at signing"):
            conn.execute(f"UPDATE billing_claims SET {col} WHERE claim_id = %s", (new["claim_id"],))
    with psycopg.connect(env["owner"]) as conn, pytest.raises(psycopg.errors.UniqueViolation):   # one live claim per visit
        conn.execute("INSERT INTO billing_claims (clinic_id, encounter_id) VALUES (%s, %s)", (claim["clinic_id"], eid))
    house = CountingHouse(tmp_path)
    worker.run_once(house)
    assert str(cid) not in house.calls


@pytest.mark.parametrize("rival", ["correct", "resubmit"])
def test_two_people_acting_at_once(env, h, tmp_path, rival):
    """One wins; the other is refused. Never two live claims, never a resend next to a correction."""
    c = env["client"]
    eid, claim = clean_claim(env, h)
    cid = finish(env, h, claim, tmp_path, to="rejected")["claim_id"]
    gate, codes = threading.Barrier(2), []

    def go(path):
        gate.wait()
        codes.append(c.post(f"/claims/{cid}/{path}", headers=h["biller"], json=body_of(claim)).status_code)
    ts = [threading.Thread(target=go, args=(p,)) for p in ("correct", rival)]
    [t.start() for t in ts]; [t.join(20) for t in ts]
    assert len(codes) == 2 and codes.count(409) == 1, codes
    live = owner_rows(env, "SELECT 1 FROM billing_claims WHERE encounter_id = %s AND superseded_at IS NULL", eid)
    assert len(live) == 1


def test_migration_017_keeps_existing_claims(env, h, tmp_path, monkeypatch):
    """A database with a claim and every other migration (018 merged first), upgraded: the claim is live and unchanged; the schema equals a fresh install."""
    import shutil
    from app import migrate, seed
    url = fresh_db("ehr_017_upgrade")
    real = migrate.DIR
    for f in real.glob("*.sql"):
        if not f.name.startswith(("017", "020", "022", "027", "028", "037", "041", "044", "048", "051", "052", "053", "054", "056", "057", "059", "061", "062")):   # the others build on 017
            shutil.copy(f, tmp_path / f.name)
    monkeypatch.setattr(migrate, "DIR", tmp_path)
    migrate.migrate(url)
    seed.seed(url)
    with psycopg.connect(url) as c:
        cid = c.execute("WITH e AS (INSERT INTO encounters (clinic_id, patient_id, provider_id) SELECT p.clinic_id, patient_id, user_id "
                        "FROM patients p JOIN users u USING (clinic_id) WHERE role = 'provider' LIMIT 1 RETURNING *) "
                        "INSERT INTO billing_claims (clinic_id, encounter_id, clearinghouse_status, denial_code) "
                        "SELECT clinic_id, encounter_id, 'denied', 'CO-97' FROM e RETURNING claim_id").fetchone()[0]
    monkeypatch.setattr(migrate, "DIR", real)
    migrate.migrate(url)
    fresh = fresh_db("ehr_017_fresh")
    migrate.migrate(fresh)
    assert schema(url) == schema(fresh) and privileges(url) == privileges(fresh)
    with psycopg.connect(url) as c:
        assert c.execute("SELECT denial_code, frequency_code, superseded_at FROM billing_claims WHERE claim_id = %s",
                         (cid,)).fetchone() == ("CO-97", "1", None)
    with psycopg.connect(env["owner"].replace("/ehr_test", "/postgres"), autocommit=True) as c:
        for d in ("ehr_017_upgrade", "ehr_017_fresh"):
            c.execute(f"DROP DATABASE {d} WITH (FORCE)")
