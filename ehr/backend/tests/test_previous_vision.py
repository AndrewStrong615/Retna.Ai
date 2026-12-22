"""Vision with correction of earlier visits reaches the next visit's screen (context.previous), beside vision without."""
from tests.test_integrity import h, new_visit, sign  # noqa: F401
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
