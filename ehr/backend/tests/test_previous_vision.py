"""Vision with correction of earlier visits reaches the next visit's screen (context.previous), beside vision without."""
from tests.test_integrity import h, new_visit, owner_rows, sign  # noqa: F401
from tests.test_phase1 import env, login, pytestmark  # noqa: F401


def test_the_next_visit_sees_the_last_vision_with_correction(env, h):
    c = env["client"]
    eid, pid, _, body = new_visit(c, h)
    r = c.put(f"/encounters/{eid}/findings", headers=h["technician"], json={"va_cc_od": "20/25", "va_cc_os": "20/60"})
    assert r.status_code == 200, r.text
    assert sign(c, h, eid, body).status_code == 200
    nxt = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    prev = c.get(f"/encounters/{nxt}", headers=h["provider"]).json()["context"]["previous"][0]
    assert (prev["va_cc_od"], prev["va_cc_os"]) == ("20/25", "20/60")


def test_a_visit_is_never_compared_with_a_later_one(env, h):
    """A visit left unsigned while a newer one was signed: its "last visit" is the one before it, not the newer one."""
    c = env["client"]
    _, pid, _, _ = new_visit(c, h)

    def visit(day, iop, done=True):
        eid = c.post("/encounters", headers=h["provider"], json={"patient_id": pid, "date_of_service": day}).json()["encounter_id"]
        assert c.put(f"/encounters/{eid}/findings", headers=h["technician"], json={"iop_od": iop, "iop_os": 15}).status_code == 200
        if done:
            n = c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": "Cornea clear OU. Assessment: dry eye OU. Plan: tears."}).json()
            r = sign(c, h, eid, {k: n[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")})
            assert r.status_code == 200, r.text
        return eid

    first = visit("2026-03-02", 14)
    waiting = visit("2026-06-01", 21, done=False)
    newer = visit("2026-08-03", 30)
    seen = lambda eid: [p["encounter_id"] for p in c.get(f"/encounters/{eid}", headers=h["provider"]).json()["context"]["previous"]]  # noqa: E731
    assert seen(waiting) == [first]
    assert seen(first) == []
    assert seen(newer) == [first]      # the waiting one is not signed, so it is no "last visit" yet
    # the waiting visit says that a newer one was signed; the newest has nothing newer
    later = lambda eid: c.get(f"/encounters/{eid}", headers=h["provider"]).json()["context"]["newer_visit"]  # noqa: E731
    assert (later(first), later(waiting), later(newer)) == ("2026-08-03", "2026-08-03", None)
    # two signed on one day: the second is compared with the first, the first not with the second
    second = visit("2026-08-03", 28)
    assert seen(second)[0] == newer and seen(newer) == [first]


def test_the_numbers_of_the_last_eight_visits_reach_the_screen(env, h):
    """context.trend, for the small lines in the eye cards: the visits before this one, newest first, as signed; not measured stays empty."""
    c = env["client"]
    _, pid, _, _ = new_visit(c, h)

    def visit(day, **measured):
        eid = c.post("/encounters", headers=h["provider"], json={"patient_id": pid, "date_of_service": day}).json()["encounter_id"]
        if measured:
            assert c.put(f"/encounters/{eid}/findings", headers=h["technician"], json=measured).status_code == 200
        return eid

    def signed(*a, **k):
        eid = visit(*a, **k)
        n = c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": "Cornea clear OU. Assessment: dry eye OU. Plan: tears."}).json()
        assert sign(c, h, eid, {k: n[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}).status_code == 200
        return eid

    ids = [signed(f"2026-0{m}-02", iop_od=10 + m) for m in range(1, 9)] + [signed("2026-09-02")]
    assert c.post(f"/encounters/{ids[4]}/amend", headers=h["provider"], json={"text": "Pressure OD was 25."}).status_code == 201
    visit("2026-09-20", iop_od=40)                                   # never signed: not on file yet
    now = visit("2026-10-02", iop_od=30)
    ctx = c.get(f"/encounters/{now}", headers=h["provider"]).json()["context"]
    assert [t["encounter_id"] for t in ctx["trend"]] == ids[:0:-1]   # eight, the oldest left out
    assert [t["iop_od"] for t in ctx["trend"]] == [None, 18, 17, 16, 15, 14, 13, 12] and {t["iop_os"] for t in ctx["trend"]} == {None}
    assert [t["encounter_id"] for t in ctx["trend"] if t["amended"]] == [ids[4]]
    assert not {"assessment_text", "plan_text", "amendments"} & set(ctx["trend"][0]) and len(ctx["previous"]) == 3
    # opened later, an earlier visit still shows only what came before it
    assert [t["iop_od"] for t in c.get(f"/encounters/{ids[2]}", headers=h["provider"]).json()["context"]["trend"]] == [12, 11]
    # every visit whose numbers were shown is in the record of who saw what
    seen = {r["record_id"] for r in owner_rows(env, "SELECT DISTINCT record_id FROM audit_logs WHERE action = 'READ' AND table_name = 'encounters' AND detail->>'route' = '/encounters/{encounter_id}'")}
    assert set(ids[1:]) <= seen
