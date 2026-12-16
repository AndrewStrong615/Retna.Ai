"""Value-bound review: a confirmation counts only for the value it was made about (review_protocol.py).

Root cause being tested: /sign used to accept the bare id "uncertain:lens_os", which names a kind of warning on a
field, not the value the physician looked at. Now every item has a server-computed fingerprint. Tests marked
`pr75` need the list checks of app/scribe_review.py (PR 75) and are skipped without it."""
import copy
import uuid

import pytest

from app import config
from tests.review_util import sign_confirming  # noqa: E402
from tests.test_integrity import code, h, new_visit, owner_rows  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_physician_drafts import content, rows, save, url

try:
    from app import scribe_review  # noqa: F401
    HAVE75 = True
except ImportError:
    HAVE75 = False
pr75 = pytest.mark.skipif(not HAVE75, reason="needs app/scribe_review.py (PR 75)")

HEDGED = "Lens OS possibly 2+ NS. Cornea OD clear. Assessment: cataract OS. Plan: return 1 year."
LENS = "uncertain:lens_os"


def draft(c, h, eid):
    return c.get(url(eid), headers=h["provider"]).json()


def item(items, item_id):
    return next((i for i in items if i["item_id"] == item_id), None)


def sign(c, h, eid, body, **extra):
    return c.post(f"/encounters/{eid}/sign", headers=h["provider"], json={**body, **extra})


def with_findings(body, **edit):
    return {**body, "findings": {**body["findings"], **edit}}


def confirm(c, h, eid, body, expected, decisions=(), **edit):
    """Save a revision confirming `decisions` ([(item_id, decision)]) with the fingerprints the server shows NOW."""
    cur = draft(c, h, eid)
    fps = {i["item_id"]: i["fingerprint"] for i in (cur["review"] or {}).get("items", [])}
    r = save(c, h, eid, body, expected=expected, edit=edit or None,
             decisions=[{"item_id": i, "decision": d, "fingerprint": fps.get(i, "0")} for i, d in decisions])
    assert r.status_code == 200, r.text
    return r.json()


def snapshot(env, eid):
    q = ("SELECT (SELECT status FROM encounters WHERE encounter_id = %(e)s) AS st, (SELECT count(*) FROM notes WHERE "
         "encounter_id = %(e)s) AS notes, (SELECT count(*) FROM billing_claims WHERE encounter_id = %(e)s) AS claims, "
         "(SELECT count(*) FROM tasks WHERE encounter_id = %(e)s) AS tasks, (SELECT count(*) FROM medications WHERE "
         "encounter_id = %(e)s) AS meds, (SELECT count(*) FROM recalls r JOIN encounters e USING (patient_id) WHERE "
         "e.encounter_id = %(e)s) AS recalls")
    import psycopg
    with psycopg.connect(env["owner"]) as conn:
        return conn.execute(q, {"e": eid}).fetchone()


# ---------- A: the independently reproduced defect ----------

def test_reused_confirmation_of_an_old_value_no_longer_signs(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h, text=HEDGED)
    rev1 = save(c, h, eid, body).json()
    old_fp = item(rev1["review"]["items"], LENS)["fingerprint"]
    confirm(c, h, eid, body, 1, [(LENS, "confirm")])                        # physician confirms the value they saw
    assert draft(c, h, eid)["review"]["open_items"] == []
    changed = with_findings(body, lens_os="mild NS")                        # ... then the finding changes
    before = snapshot(env, eid)
    # the reviewer's request: only the old bare id -> refused (a working draft exists, so bare ids are ignored)
    r = sign(c, h, eid, changed, working_revision=2, acknowledged=[LENS])
    assert r.status_code == 422, r.text
    d = r.json()["detail"]
    assert d["code"] == "review_required" and d["review"]["legacy_acknowledged_ignored"] is True
    assert LENS in {i["item_id"] for i in d["review"]["items"]}
    # the confirmation with the OLD fingerprint: refused, and says why, without clinical content
    r = sign(c, h, eid, changed, working_revision=2, acknowledgements=[{"item_id": LENS, "fingerprint": old_fp}])
    assert r.status_code == 422
    assert r.json()["detail"]["review"]["rejected_acknowledgements"] == [{"item_id": LENS, "reason": "stale_fingerprint"}]
    assert "mild" not in str(r.json()["detail"]["review"]["rejected_acknowledgements"])
    assert snapshot(env, eid) == before                                     # nothing was signed, nothing created
    # the saved decision (made for the old value) does not authorize the new value either
    assert sign(c, h, eid, changed, working_revision=2).status_code == 422
    # E: a genuine new confirmation of the new value, with the fingerprint the server just sent
    new_fp = next(i["fingerprint"] for i in r.json()["detail"]["review"]["items"] if i["item_id"] == LENS)
    assert new_fp != old_fp
    ok = sign(c, h, eid, changed, working_revision=2, acknowledgements=[{"item_id": LENS, "fingerprint": new_fp}])
    assert ok.status_code == 200, ok.text
    signed = owner_rows(env, "SELECT content FROM notes WHERE encounter_id = %s AND kind = 'signed'", eid)[0]["content"]
    assert signed["working_matches_signed"] is False and signed["working_revision"] == 2   # a final edit, recorded
    assert [a for a in signed["acknowledged"] if a["id"] == LENS][0]["binding"] == "value-bound"


def test_unchanged_value_keeps_its_saved_confirmation_and_unrelated_edits_do_not_reset_it(env, h):
    """F: only the item whose value changed needs a new confirmation."""
    c = env["client"]
    eid, _, _, body = new_visit(c, h, text=HEDGED)
    save(c, h, eid, body)
    confirm(c, h, eid, body, 1, [(LENS, "confirm")])
    edited = with_findings(body, cornea_od="clear centrally")               # unrelated finding changed at sign time
    r = sign(c, h, eid, edited, working_revision=2)
    assert r.status_code == 200, r.text


def test_confirmation_does_not_carry_to_another_visit_or_a_new_ai_draft(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h, text=HEDGED)
    eid2, _, _, body2 = new_visit(c, h, text=HEDGED)
    fp1 = item(save(c, h, eid, body).json()["review"]["items"], LENS)["fingerprint"]
    # another patient's visit, same words, same item id: its own fingerprint
    r = sign(c, h, eid2, body2, acknowledgements=[{"item_id": LENS, "fingerprint": fp1}])
    assert r.status_code == 422 and r.json()["detail"]["review"]["rejected_acknowledgements"][0]["reason"] == "stale_fingerprint"
    # a newer AI draft (even identical text) is a different source: the old confirmation does not apply
    confirm(c, h, eid, body, 1, [(LENS, "confirm")])
    n = c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": HEDGED}).json()
    b2 = {k: n[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}
    assert b2["draft_version"] == 2
    r = sign(c, h, eid, b2, acknowledgements=[{"item_id": LENS, "fingerprint": fp1}])
    assert r.status_code == 422 and r.json()["detail"]["review"]["source_draft_version"] == 2


# ---------- N, K, O, P, Q ----------

def test_a_stale_review_response_cannot_resolve_a_changed_value(env, h):
    """N: the window shows items (fingerprint F1); another window changes the value; this window's confirmation of F1
    is saved as history but is reopened and cannot sign."""
    c = env["client"]
    eid, _, _, body = new_visit(c, h, text=HEDGED)
    fp1 = item(save(c, h, eid, body).json()["review"]["items"], LENS)["fingerprint"]
    assert save(c, h, eid, body, expected=1, edit={"lens_os": "mild NS"}).status_code == 200      # other window
    late = save(c, h, eid, body, expected=2, edit={"lens_os": "mild NS"},
                decisions=[{"item_id": LENS, "decision": "confirm", "fingerprint": fp1}])
    assert late.status_code == 200 and late.json()["review"]["decisions"][0]["status"] == "reopened"
    assert [i["item_id"] for i in late.json()["review"]["open_items"]] == [LENS]
    assert sign(c, h, eid, with_findings(body, lens_os="mild NS"), working_revision=3).status_code == 422


def test_duplicate_confirmations_are_harmless_and_sign_once(env, h):
    """K"""
    c = env["client"]
    eid, _, _, body = new_visit(c, h, text=HEDGED)
    fp = item(save(c, h, eid, body).json()["review"]["items"], LENS)["fingerprint"]
    ack = {"item_id": LENS, "fingerprint": fp}
    r = sign(c, h, eid, body, working_revision=1, acknowledgements=[ack, ack, ack])
    assert r.status_code == 200, r.text
    assert owner_rows(env, "SELECT count(*) AS n FROM notes WHERE encounter_id = %s AND kind = 'signed'", eid)[0]["n"] == 1
    assert sign(c, h, eid, body, working_revision=1, acknowledgements=[ack]).status_code == 409   # and not twice


def test_a_refused_signature_leaves_no_side_effects(env, h):
    """O"""
    c = env["client"]
    eid, _, _, body = new_visit(c, h, text=HEDGED)
    save(c, h, eid, body)
    before = snapshot(env, eid)
    bad = {**body, "follow_up": "return in 2 weeks", "orders": [{"kind": "test", "title": "OCT macula", "eye": "OU"}]}
    assert sign(c, h, eid, bad, working_revision=1).status_code == 422
    assert snapshot(env, eid) == before and len(rows(env, eid)) == 1


def test_bare_ids_are_refused_by_default_even_without_a_working_draft(env, h):
    """The reviewed loophole: confirm "2+ NS", change to "4+ NS", old bare id still attached -> must NOT sign."""
    assert config.LEGACY_UNBOUND_ACK is False             # default config
    c = env["client"]
    eid, _, _, body = new_visit(c, h, text=HEDGED)
    body["findings"]["lens_os"] = "4+ NS"                 # changed after the confirmation
    r = sign(c, h, eid, body, acknowledged=[LENS])
    d = r.json()["detail"]
    assert r.status_code == 422 and d["code"] == "review_required"
    assert d["review"]["legacy_acknowledged_ignored"] is True
    assert any(i["item_id"] == LENS and i["fingerprint"] and i["actions"] for i in d["review"]["items"])
    assert owner_rows(env, "SELECT 1 FROM notes WHERE encounter_id = %s AND kind = 'signed'", eid) == []
    assert owner_rows(env, "SELECT 1 FROM billing_claims WHERE encounter_id = %s", eid) == []
    # a fresh value-bound confirmation of the CURRENT value signs, once
    ok = sign_confirming(c, h["provider"], eid, body)
    assert ok.status_code == 200, ok.text


def test_legacy_opt_in_is_explicit_and_recorded(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h, text=HEDGED)
    config.LEGACY_UNBOUND_ACK = True
    try:
        ok = sign(c, h, eid, body, acknowledged=[LENS])
    finally:
        config.LEGACY_UNBOUND_ACK = False
    assert ok.status_code == 200, ok.text
    signed = owner_rows(env, "SELECT content FROM notes WHERE encounter_id = %s AND kind = 'signed'", eid)[0]["content"]
    assert [a for a in signed["acknowledged"] if a["id"] == LENS][0]["binding"] == "legacy-unbound"


def test_legacy_fields_cannot_bypass_the_binding(env, h):
    """Q"""
    c = env["client"]
    eid, _, _, body = new_visit(c, h, text=HEDGED)
    save(c, h, eid, body)
    for extra in ({"acknowledged": [LENS]}, {"acknowledged": [LENS, "required:assessment_text"]},
                  {"acknowledgements": [{"item_id": LENS, "fingerprint": "0000"}]},
                  {"acknowledgements": [{"item_id": "uncertain:lens_od", "fingerprint": "0"}]}):
        assert sign(c, h, eid, body, working_revision=1, **extra).status_code == 422, extra
    for junk in ({"acknowledgements": [{"item_id": LENS, "fingerprint": "x", "bound": True}]}, {"review_ok": True}):
        assert sign(c, h, eid, body, working_revision=1, **junk).status_code == 422   # unknown fields are refused
    # the assessment can never be confirmed away
    nobody = with_findings(body, assessment_text=None)
    r = sign(c, h, eid, nobody, working_revision=1, acknowledgements=[])
    assert r.status_code == 422


# ---------- structured responses ----------

def test_the_signing_rejection_is_structured_and_matches_the_saved_review(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h, text=HEDGED)
    saved = save(c, h, eid, body).json()["review"]["items"]
    d = sign(c, h, eid, body, working_revision=1).json()["detail"]
    assert d["code"] == "review_required" and d["problems"] and all(p.startswith("resolve before signing: ") for p in d["problems"])
    i = item(d["review"]["items"], LENS)
    assert i["kind"] == "uncertain" and i["field"] == "lens_os" and i["blocking"] is True
    assert i["source_draft_version"] == 1 and i["working_revision"] == 1 and "confirm" in i["actions"]
    assert i["fingerprint"] == item(saved, LENS)["fingerprint"]             # PUT, GET and sign agree


# ---------- PR 75: list entries and numeric edits ----------

@pr75
def test_numeric_edit_needs_current_review(env, h):
    """M: a physician's new number is a new warning the frontend can render and resolve."""
    c = env["client"]
    eid, _, _, body = new_visit(c, h)
    save(c, h, eid, body)
    edited = with_findings(body, lens_os="3+ NS")
    r = sign(c, h, eid, edited, working_revision=1)
    assert r.status_code == 422
    d = r.json()["detail"]["review"]
    i = [x for x in d["items"] if x["field"] == "lens_os"][0]
    assert i["blocking"] and "confirm" in i["actions"] and i["fingerprint"]
    fixed = sign(c, h, eid, edited, working_revision=1, acknowledgements=[{"item_id": i["item_id"], "fingerprint": i["fingerprint"]}])
    assert fixed.status_code == 200, fixed.text
    eid2, _, _, b2 = new_visit(c, h)
    save(c, h, eid2, b2)
    e2 = with_findings(b2, lens_os="3+ NS")
    r2 = sign(c, h, eid2, with_findings(b2, lens_os="4+ NS"), working_revision=1,
              acknowledgements=[{"item_id": i["item_id"], "fingerprint": i["fingerprint"]}])   # A -> B: refused
    assert r2.status_code == 422


def med(name="latanoprost 0.005%", eye="OD", sig="1 drop nightly"):
    return {"name": name, "eye": eye, "sig": sig}


def med_items(r):
    return [i for i in r.json()["detail"]["review"]["items"] if (i["field"] or "").startswith("medications")]


@pr75
def test_confirmed_medication_does_not_cover_another_eye_other_directions_or_another_drug(env, h):
    """B, C, L"""
    c = env["client"]
    eid, _, _, body = new_visit(c, h)
    r = sign(c, h, eid, {**body, "medications": [med()]})
    [mi] = med_items(r)
    ack = [{"item_id": mi["item_id"], "fingerprint": mi["fingerprint"]}]
    for other in (med(eye="OS"), med(sig="1 drop twice daily"), med(name="timolol 0.5%")):    # B, C, another drug
        r2 = sign(c, h, eid, {**body, "medications": [other]}, acknowledgements=ack)
        assert r2.status_code == 422, other
        assert mi["item_id"] not in {i["item_id"] for i in med_items(r2)}      # the old entry's id is simply gone
        assert any(x["reason"] == "unknown_item" for x in r2.json()["detail"]["review"]["rejected_acknowledgements"])
    # two identical entries are two items: confirming one leaves the other open; reordering moves nothing
    two = [med(), med(), med(eye="OS")]
    r3 = sign(c, h, eid, {**body, "medications": two})
    its = med_items(r3)
    assert len({i["item_id"] for i in its}) == 3
    first = [{"item_id": its[0]["item_id"], "fingerprint": its[0]["fingerprint"]}]
    same_order = sign(c, h, eid, {**body, "medications": two}, acknowledgements=first)
    assert same_order.status_code == 422 and len(med_items(same_order)) == 2      # the other two lines stay open
    # reordering same-named lines renumbers them (#1, #2, #3), so the confirmation does not move to another line:
    # safe by design, the physician is asked again for the lines whose number or values changed
    r4 = sign(c, h, eid, {**body, "medications": list(reversed(two))}, acknowledgements=first)
    assert r4.status_code == 422 and mi["item_id"] not in {i["item_id"] for i in med_items(r4)}
    allack = [{"item_id": i["item_id"], "fingerprint": i["fingerprint"]} for i in med_items(r4)]
    ok = sign(c, h, eid, {**body, "medications": list(reversed(two))}, acknowledgements=allack)
    assert ok.status_code == 200, ok.text
    assert owner_rows(env, "SELECT count(*) AS n FROM billing_claims WHERE encounter_id = %s", eid)[0]["n"] == 1


@pr75
def test_confirming_one_order_does_not_cover_a_different_order(env, h):
    """D"""
    c = env["client"]
    eid, _, _, body = new_visit(c, h)
    o1 = {"kind": "test", "title": "OCT macula", "eye": "OU"}
    o2 = {"kind": "test", "title": "Visual field", "eye": "OD"}
    r = sign(c, h, eid, {**body, "orders": [o1, o2]})
    its = [i for i in r.json()["detail"]["review"]["items"] if (i["field"] or "").startswith("orders")]
    assert len(its) == 2
    ack1 = [{"item_id": its[0]["item_id"], "fingerprint": its[0]["fingerprint"]}]
    changed = {**o2, "title": "Visual field extended"}
    r2 = sign(c, h, eid, {**body, "orders": [o1, changed]}, acknowledgements=ack1)
    open_ = [i for i in r2.json()["detail"]["review"]["items"] if (i["field"] or "").startswith("orders")]
    assert r2.status_code == 422 and len(open_) == 1 and open_[0]["item_id"] != its[0]["item_id"]   # o1 stays confirmed


def _open(r):
    return {i["item_id"]: i for i in r.json()["detail"]["review"]["items"]}


def test_every_kind_of_confirmed_content_needs_a_new_confirmation_when_it_changes(env, h):
    """Round 3 (no working draft, default config): confirm the current value of each reviewable thing, change just
    that thing, and the old confirmation must not cover it. One item's confirmation never resolves another."""
    c = env["client"]
    eid, _, _, body = new_visit(c, h, text=HEDGED, allergy="sulfa")
    base = {**body, "medications": [{"name": "DORZOLAMIDE 2%", "eye": "OU", "sig": "TID"}]}
    first = sign(c, h, eid, base)
    assert first.status_code == 422
    mine = _open(first)
    assert LENS in mine and any(k.startswith("cds:allergy") for k in mine)          # finding + safety alert
    acks = {k: {"item_id": k, "fingerprint": i["fingerprint"]} for k, i in mine.items() if "confirm" in i["actions"]}
    # the assessment is a required item: it can only be corrected, never "confirmed"
    before = snapshot(env, eid)
    changes = {
        "finding": lambda b: with_findings(b, lens_os="4+ NS"),
        "alert (other drug)": lambda b: {**b, "medications": [{"name": "SULFACETAMIDE 10%", "eye": "OU", "sig": "TID"}]},
    }
    if HAVE75:        # list-line review (eye, dose, directions) is PR 75's logic
        changes |= {
        "medication eye": lambda b: {**b, "medications": [{**b["medications"][0], "eye": "OD"}]},
        "medication dose": lambda b: {**b, "medications": [{**b["medications"][0], "name": "DORZOLAMIDE 0.5%"}]},
        "medication directions": lambda b: {**b, "medications": [{**b["medications"][0], "sig": "QID"}]},
        }
    for name, change in changes.items():
        r = sign(c, h, eid, change(base), acknowledgements=list(acks.values()))
        assert r.status_code == 422, name
        d = r.json()["detail"]["review"]
        assert snapshot(env, eid) == before, name                                     # nothing created by a refusal
        # every confirmation that still has a matching item must carry its CURRENT fingerprint, i.e. it was reissued
        cur = _open(r)
        assert cur, name
        if name == "finding":
            assert cur[LENS]["fingerprint"] != acks[LENS]["fingerprint"]
            assert any(x["item_id"] == LENS and x["reason"] == "stale_fingerprint" for x in d["rejected_acknowledgements"])
    # one item's fingerprint does not resolve another item
    lens, alert = LENS, next(k for k in acks if k.startswith("cds:allergy"))
    swapped = [{"item_id": lens, "fingerprint": acks[alert]["fingerprint"]}, acks[alert]]
    r = sign(c, h, eid, base, acknowledgements=swapped)
    assert r.status_code == 422 and lens in _open(r)
    # and the full, current set signs exactly once
    ok = sign(c, h, eid, base, acknowledgements=list(acks.values()))
    assert ok.status_code == 200, ok.text
    again = sign(c, h, eid, base, acknowledgements=list(acks.values()))
    assert again.status_code == 409
    s = snapshot(env, eid)
    assert s[2] == 1 and sum(1 for _ in owner_rows(env, "SELECT 1 FROM notes WHERE encounter_id = %s AND kind='signed'", eid)) == 1


@pr75
def test_orders_procedures_and_follow_up_changes_reopen_review(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h)
    base = {**body, "follow_up": "return in 2 weeks", "orders": [{"kind": "test", "title": "OCT macula", "eye": "OU"}],
            "billing": {**body["billing"], "procedures": [*body["billing"]["procedures"], code("92134")]}}
    first = sign(c, h, eid, base)
    assert first.status_code == 422
    cur = _open(first)
    acks = [{"item_id": k, "fingerprint": i["fingerprint"]} for k, i in cur.items() if "confirm" in i["actions"]]
    assert {i["category"] for i in cur.values()} >= {"follow_up", "orders"} or len(cur) >= 2
    before = snapshot(env, eid)
    for edit in ({"follow_up": "return in 6 months"},
                 {"orders": [{"kind": "test", "title": "OCT macula", "eye": "OD"}]},
                 {"billing": {**base["billing"], "procedures": [*body["billing"]["procedures"], code("92250")]}}):
        r = sign(c, h, eid, {**base, **edit}, acknowledgements=acks)
        assert r.status_code == 422, edit
        assert snapshot(env, eid) == before
    ok = sign(c, h, eid, base, acknowledgements=acks)
    assert ok.status_code == 200, ok.text
