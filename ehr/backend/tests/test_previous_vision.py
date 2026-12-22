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
