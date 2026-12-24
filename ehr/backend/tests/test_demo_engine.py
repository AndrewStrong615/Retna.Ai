"""The public demo (ehr/web, NEXT_PUBLIC_DEMO=1) runs this backend's own code in the visitor's browser, through web/demo_engine/bridge.py and its database of
one visit. Here the same 38 whole visits go through the real API with Postgres and through the bridge: note, questions, warnings, codes, and what signing
says, must be the same. If the bridge "does not know" a query, a route asks the database something new: add it to its class Db.
web/e2e/demo_visits.js then holds the page in a real browser against the bridge."""
import importlib.util
import json
import os
import pathlib
import subprocess
import sys

from tests.review_util import confirm_items
from tests.test_integrity import h  # noqa: F401
from tests.test_needless_questions import VISITS
from tests.test_phase1 import env, pytestmark  # noqa: F401

BACKEND = pathlib.Path(__file__).parents[1]
ONCE = ("structuring_ms", "note_id", "encounter_id")
LISTS = "medications", "problems", "allergies"


def browser(code: str, tmp, given: str = "") -> subprocess.CompletedProcess:
    """A Python that has what the visitor's browser has: the standard library, pydantic, backend/app and the bridge (no FastAPI, no psycopg: -S)."""
    for name in ("pydantic", "pydantic_core", "annotated_types", "typing_inspection", "typing_extensions"):
        at = pathlib.Path(importlib.util.find_spec(name).origin)
        at = at.parent if at.name == "__init__.py" else at
        if not (tmp / at.name).exists():
            (tmp / at.name).symlink_to(at)
    return subprocess.run([sys.executable, "-S", "-c", code], input=given, capture_output=True, text=True,
                          env={**os.environ, "PYTHONPATH": os.pathsep.join([str(BACKEND.parent / "web/demo_engine"), str(BACKEND), str(tmp)])})


def bridge(calls: list, tmp) -> list:
    r = browser("import json, sys\nimport bridge\nprint(json.dumps([json.loads(bridge.call(n, json.dumps(v), json.dumps(b))) for n, v, b in json.load(sys.stdin)]))", tmp, json.dumps(calls))
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def same(x):
    return {k: v for k, v in x.items() if k not in ONCE} if isinstance(x, dict) else x


def real_visit(c, h, x, n):  # noqa: F811
    pid = c.post("/patients?confirm_new=true", headers=h["frontdesk"], json={"first_name": "Vera", "last_name": f"Visitor{n}", "dob": "1957-03-14",
                                                                                           "insurance_payer_id": "DEMO1", "insurance_member_id": "M123"}).json()["patient_id"]
    for name, eye, sig in x["chart"].get("medications", ()):
        assert c.post(f"/patients/{pid}/medications", headers=h["technician"], json={"name": name, "eye": eye, "sig": sig}).status_code < 300
    for code, text, eye in x["chart"].get("problems", ()):
        assert c.post(f"/patients/{pid}/problems", headers=h["provider"], json={"code": code, "description": text, "eye": eye}).status_code < 300
    for s in x["chart"].get("allergies", ()):
        assert c.post(f"/patients/{pid}/allergies", headers=h["technician"], json={"substance": s}).status_code < 300
    eid = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    r = c.put(f"/encounters/{eid}/findings", headers=h["technician"], json=x["base"])
    assert r.status_code == 200, r.text
    return eid


def test_the_demo_makes_the_servers_notes(env, h, tmp_path):  # noqa: F811
    c, calls, real = env["client"], [], []
    for n, x in enumerate(VISITS.values()):
        eid = real_visit(c, h, x, n)
        before = c.get(f"/encounters/{eid}", headers=h["provider"]).json()
        e = {k: v for k, v in before.items() if k not in ("findings", "context", "notes")}
        who = {k: e[k] for k in ("first_name", "last_name", "dob")}
        visit = {"today": e["date_of_service"], "user": e["provider_id"], "encounter": e, "patient": who, "corrections": [], "findings": before["findings"],
                 **{k: before["context"][k] for k in LISTS}, "recalls": [], "ai_draft": None, "last_version": 0, "working": None}
        r = c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": x["say"]})
        assert r.status_code == 200, r.text
        real.append(r.json())
        calls.append(["process", visit, {"transcript": x["say"]}])
    made = bridge(calls, tmp_path)
    for name, a, b in zip(VISITS, made, real, strict=True):
        assert same(a["answer"]) == same(b), name

    # signing: the same refusal; and once what it names is confirmed, the same claim, corrections and return visits
    signed, todo = 0, []
    for x, (_, visit, _), a, b in zip(VISITS.values(), calls, made, real, strict=True):
        body = {k: b[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}
        if not body["billing"]["icd10_codes"]:
            body["billing"] = {**body["billing"], "icd10_codes": [{"code": code, "description": text, "eye": eye} for code, text, eye in x["dx"]]}
        todo.append((x["name"], {**visit, "ai_draft": a["rows"][0][1], "last_version": 1}, body))
    for _ in range(2):
        again, answers = [], bridge([["sign", visit, body] for _, visit, body in todo], tmp_path)
        for (name, visit, body), a in zip(todo, answers, strict=True):
            r = c.post(f"/encounters/{visit['encounter']['encounter_id']}/sign", headers=h["provider"], json=body)
            r, status = r.json(), r.status_code
            if status != 200:
                assert (a.get("status"), a.get("detail")) == (status, r["detail"]), name
                if isinstance(r["detail"], dict) and r["detail"].get("review"):
                    again.append((name, visit, {**body, "acknowledgements": confirm_items(r["detail"]["review"]["items"])}))
                continue
            signed += 1
            d = a["answer"]
            assert float(r["claim"]["total_charges"]) == float(d["total_charges"]) and r["corrections"] == d["corrections"], name
            assert [x[:10] for x in r["recalls_due"]] == d["returns"] and set(d["claim_reasons"]) <= set(r["claim_review"]), name
        todo = again
    assert signed > 30, signed


def test_a_query_nobody_told_the_bridge_about_is_an_error(tmp_path):
    assert "does not know" in browser("import bridge\nbridge.Db(dict(encounter={}, corrections=[], patient={}, recalls=[], last_version=0)).execute('SELECT * FROM something_new', ())", tmp_path).stderr
