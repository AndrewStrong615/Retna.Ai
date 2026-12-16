"""Round 4: distinct medication safety alerts have distinct identities and are bound to everything reviewed.

The reviewed defect: two allergy records that both hit DORZOLAMIDE produced the SAME item id, so ONE confirmation
resolved BOTH and /sign answered 200. Real FastAPI + PostgreSQL, synthetic patients only."""
import psycopg

from tests.review_util import confirm_items
from tests.test_integrity import h, new_visit, owner_rows  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_physician_drafts import rows, save, url
from tests.test_review_binding import snapshot

DORZ = {"name": "DORZOLAMIDE 2%", "eye": "OU", "sig": "TID"}


def sign(c, h, eid, body, **extra):
    return c.post(f"/encounters/{eid}/sign", headers=h["provider"], json={**body, **extra})


def two_allergies(c, h, reaction="rash"):
    """sulfa + a separate dorzolamide allergy (own reaction): two records, both hit DORZOLAMIDE."""
    eid, pid, _, body = new_visit(c, h, allergy="sulfa")
    r = c.post(f"/patients/{pid}/allergies", headers=h["frontdesk"], json={"substance": "dorzolamide", "reaction": reaction})
    assert r.status_code in (200, 201), r.text
    return eid, pid, {**body, "medications": [DORZ]}


def alerts(r):
    return {i["item_id"]: i for i in r.json()["detail"]["review"]["items"] if i["kind"] == "alert"}


def ack(items, *ids):
    return [{"item_id": i, "fingerprint": items[i]["fingerprint"]} for i in ids]


def others(r, exclude=("alert",)):
    return [i for i in r.json()["detail"]["review"]["items"] if i["kind"] not in exclude]


def test_two_allergies_are_two_alerts_and_each_needs_its_own_confirmation(env, h):          # A, B, C, N
    c = env["client"]
    eid, _, body = two_allergies(c, h)
    first = sign(c, h, eid, body)
    al = alerts(first)
    assert len(al) == 2 and len(set(al)) == 2                      # distinct ids, even if the display text were equal
    a, b = list(al)
    assert not any(a.endswith(x) for x in (b[-8:],))               # the source record is part of the id
    rest = [i for i in confirm_items(first.json()["detail"]["review"]["items"]) if i["item_id"] not in al]
    before = snapshot(env, eid)
    for only in (a, b):                                            # A: first only, B: second only
        r = sign(c, h, eid, body, acknowledgements=rest + ack(al, only))
        assert r.status_code == 422, only
        assert set(alerts(r)) == ({a, b} - {only})                 # the OTHER one stays open
        assert snapshot(env, eid) == before                        # nothing signed, no claim/task/medication/recall
        assert owner_rows(env, "SELECT 1 FROM medications WHERE encounter_id = %s", eid) == []
    ok = sign(c, h, eid, body, acknowledgements=rest + ack(al, a, b))                          # C
    assert ok.status_code == 200, ok.text
    signed = owner_rows(env, "SELECT content FROM notes WHERE encounter_id = %s AND kind = 'signed'", eid)[0]["content"]
    assert {a, b} <= {x["id"] for x in signed["acknowledged"]}
    tasks = owner_rows(env, "SELECT kind FROM tasks WHERE encounter_id = %s AND kind = 'clinical'", eid)
    assert len(tasks) >= 2                                         # one safety-review task per overridden alert
    assert sign(c, h, eid, body, acknowledgements=rest + ack(al, a, b)).status_code == 409


def test_the_same_confirmation_twice_never_covers_the_other_alert(env, h):                  # K
    c = env["client"]
    eid, _, body = two_allergies(c, h)
    al = alerts(sign(c, h, eid, body))
    a, b = list(al)
    full = [i for i in confirm_items(sign(c, h, eid, body).json()["detail"]["review"]["items"]) if i["item_id"] not in al]
    r = sign(c, h, eid, body, acknowledgements=full + ack(al, a) * 3 + [{"item_id": b, "fingerprint": al[a]["fingerprint"]}])
    assert r.status_code == 422 and b in alerts(r)                 # the first alert's fingerprint does not fit the second
    assert any(x["item_id"] == b and x["reason"] == "stale_fingerprint" for x in r.json()["detail"]["review"]["rejected_acknowledgements"])


def test_two_lines_of_the_same_drug_are_two_alerts(env, h):                                 # E
    c = env["client"]
    eid, _, body = two_allergies(c, h)
    two = {**body, "medications": [DORZ, {**DORZ, "eye": "OD"}]}
    first = sign(c, h, eid, two)
    al = alerts(first)
    assert len(al) == 4 and len(set(al)) == 4
    rest = [i for i in confirm_items(first.json()["detail"]["review"]["items"]) if i["item_id"] not in al]
    most = list(al)[:3]
    r = sign(c, h, eid, two, acknowledgements=rest + ack(al, *most))
    assert r.status_code == 422 and len(alerts(r)) == 1


def test_changed_medication_or_chart_record_invalidates_the_confirmation(env, h):          # F, G, H, L
    c = env["client"]
    eid, pid, body = two_allergies(c, h)
    first = sign(c, h, eid, body)
    al = alerts(first)
    allitems = confirm_items(first.json()["detail"]["review"]["items"])
    for edit in ({"eye": "OD"}, {"sig": "QID"}, {"name": "DORZOLAMIDE 2% OU"}, {"strength": "2%"} if False else {"sig": "TID PRN"}):
        r = sign(c, h, eid, {**body, "medications": [{**DORZ, **edit}]}, acknowledgements=allitems)
        assert r.status_code == 422, edit
        cur = alerts(r)
        assert cur, edit                                           # the alerts are open again on the changed line
        for k, i in cur.items():
            assert all(i["fingerprint"] != x["fingerprint"] for x in allitems if x["item_id"] == k)
    # relevant chart information changes (the allergy's recorded reaction): the old confirmation no longer counts
    with psycopg.connect(env["owner"]) as conn:
        conn.execute("UPDATE allergies SET reaction = 'anaphylaxis' WHERE patient_id = %s AND substance = 'dorzolamide'", (pid,))
    r = sign(c, h, eid, body, acknowledgements=allitems)
    assert r.status_code == 422 and len(alerts(r)) >= 1
    # an unrelated edit (the follow-up text) keeps every valid confirmation valid
    fresh = confirm_items(r.json()["detail"]["review"]["items"])
    cur = [i for i in allitems if i["item_id"] not in alerts(r)]
    ok = sign(c, h, eid, {**body, "follow_up": "return in 1 year"}, acknowledgements=cur + fresh)
    assert ok.status_code == 200, ok.text


def test_drug_disease_alerts_are_distinct_per_problem_record(env, h):                       # D
    c = env["client"]
    eid, pid, _, body = new_visit(c, h)
    for desc, code in (("asthma", "J45.909"), ("COPD", "J44.9")):
        r = c.post(f"/patients/{pid}/problems", headers=h["provider"], json={"description": desc, "code": code, "eye": "NA"})
        assert r.status_code in (200, 201), r.text
    body = {**body, "medications": [{"name": "TIMOLOL 0.5%", "eye": "OU", "sig": "BID"}]}
    first = sign(c, h, eid, body)
    al = {k: v for k, v in alerts(first).items() if k.startswith("cds:disease")}
    assert len(al) == 2
    rest = [i for i in confirm_items(first.json()["detail"]["review"]["items"]) if i["item_id"] not in al]
    a, b = list(al)
    r = sign(c, h, eid, body, acknowledgements=rest + ack(al, a))
    assert r.status_code == 422 and set(k for k in alerts(r) if k.startswith("cds:disease")) == {b}
    assert sign(c, h, eid, body, acknowledgements=rest + ack(al, a, b)).status_code == 200


def test_alert_identities_are_the_same_in_get_put_and_sign_and_saved_decisions_count(env, h):  # I, J, O
    c = env["client"]
    eid, _, body = two_allergies(c, h)
    save_r = save(c, h, eid, body)
    assert save_r.status_code == 200, save_r.text
    put_items = {i["item_id"]: i for i in save_r.json()["review"]["items"] if i["kind"] == "alert"}
    get_items = {i["item_id"]: i for i in c.get(url(eid), headers=h["provider"]).json()["review"]["items"] if i["kind"] == "alert"}
    r = sign(c, h, eid, body, working_revision=1)
    sign_items = alerts(r)
    assert set(put_items) == set(get_items) == set(sign_items) and len(put_items) == 2
    assert {k: v["fingerprint"] for k, v in put_items.items()} == {k: v["fingerprint"] for k, v in sign_items.items()}
    a, b = list(put_items)
    others_ = confirm_items([i for i in c.get(url(eid), headers=h["provider"]).json()["review"]["items"] if i["kind"] != "alert"])
    # saved decision for ONE alert only: the other stays open at sign
    save(c, h, eid, body, expected=1, decisions=[{"item_id": a, "decision": "confirm", "fingerprint": put_items[a]["fingerprint"]}])
    r2 = sign(c, h, eid, body, working_revision=2, acknowledgements=others_)
    assert r2.status_code == 422 and set(alerts(r2)) == {b}
    r3 = sign(c, h, eid, body, working_revision=2, acknowledgements=others_ + ack(put_items, b))
    assert r3.status_code == 200, r3.text


def test_concurrent_signing_with_both_alerts_confirmed_signs_once(env, h):                  # M
    from tests.test_physician_draft_races import parallel
    c = env["client"]
    eid, _, body = two_allergies(c, h)
    first = sign(c, h, eid, body)
    full = confirm_items(first.json()["detail"]["review"]["items"])
    call = lambda cl: cl.post(f"/encounters/{eid}/sign", headers=h["provider"], json={**body, "acknowledgements": full})
    res = parallel(h, call, call, call, call)
    codes = sorted(r.status_code for r in res)
    assert codes.count(200) == 1 and set(codes) <= {200, 409}, codes
    assert snapshot(env, eid)[2] == 1


def test_a_colliding_id_is_made_unique_not_collapsed(env, h, monkeypatch):
    """Fail safe: if two blocking alerts ever arrive with one id, both stay open and each needs its own confirmation."""
    from app import cds
    real = cds.alerts

    def clash(*a, **k):
        out = real(*a, **k)
        return [{**x, "id": "cds:allergy:same"} for x in out]
    monkeypatch.setattr(cds, "alerts", clash)
    c = env["client"]
    eid, _, body = two_allergies(c, h)
    first = sign(c, h, eid, body)
    al = alerts(first)
    assert len(al) == 2 and set(al) == {"cds:allergy:same", "cds:allergy:same~2"}
    rest = [i for i in confirm_items(first.json()["detail"]["review"]["items"]) if i["item_id"] not in al]
    r = sign(c, h, eid, body, acknowledgements=rest + ack(al, "cds:allergy:same"))
    assert r.status_code == 422 and set(alerts(r)) == {"cds:allergy:same~2"}
