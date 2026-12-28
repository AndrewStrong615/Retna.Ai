"""The public demo (ehr/web, NEXT_PUBLIC_DEMO=1) must do what the server does. Its backend is web/lib/demo.ts, which keeps the made-up clinic, and this very
backend/app, run in the visitor's browser through web/demo_engine/bridge.py. Here the same requests go to the real API with Postgres and to the demo's backend
(web/demo_engine/in_node.mjs: no browser, needs `node`), and the answers and charts afterwards must be the same. If the bridge "does not know" a query, a route
asks the database something new: add it to its class Db. web/e2e/demo_visits.js then holds the page in a real browser against backend/app.

What the demo leaves out on purpose stands in LEFT_OUT (web/components/Demo.tsx); LEFT_OUT here lists the same parts of an answer."""
import datetime as dt
import json
import os
import pathlib
import re
import subprocess
import sys
import time
import uuid

import pytest

from app import med_list
from tests.review_util import confirm_items
from tests.test_integrity import h  # noqa: F401
from tests.test_needless_questions import VISITS
from tests.test_phase1 import env, pytestmark  # noqa: F401

WEB = pathlib.Path(__file__).parents[2] / "web"
NOTE = ("draft_version", "findings", "billing", "orders", "medications", "follow_up")
BASE = {"iop_od": 15, "iop_os": 16, "va_sc_od": "20/20", "va_sc_os": "20/20"}
MILD = {"code": "H40.1131", "description": "Primary open-angle glaucoma, bilateral, mild stage", "eye": "OU"}
WET = {"code": "H35.3211", "description": "Exudative age-related macular degeneration, right eye, with active choroidal neovascularization", "eye": "OD"}


class Real:
    def __init__(self, env, h):  # noqa: F811
        self.c, self.h = env["client"], h

    def __call__(self, role, method, path, body=None):
        r = self.c.request(method, path, headers=self.h[role], json=body)
        return r.status_code if r.status_code > 299 else 200, r.json()


class Demo:
    def __init__(self):
        self.p = subprocess.Popen(["node", "--experimental-transform-types", "--no-warnings", str(WEB / "demo_engine/in_node.mjs")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                  env={**os.environ, "DEMO_PYTHON": sys.executable, "TZ": "UTC"})

    def __call__(self, role, method, path, body=None):
        return self.together((role, method, path, body))[0]

    def together(self, *calls):
        """All at the same moment, as from two tabs."""
        self.p.stdin.write(json.dumps(calls) + "\n")
        self.p.stdin.flush()
        answers = json.loads(self.p.stdout.readline())
        assert all(a["status"] < 599 for a in answers), answers
        return [(a["status"], a["json"]) for a in answers]


@pytest.fixture(scope="module")
def both(env, h):  # noqa: F811
    demo = Demo()
    yield Real(env, h), demo
    demo.p.kill()


def ok(answer):
    assert answer[0] == 200, answer
    return answer[1]


def new_visit(a, chart=None, base=BASE, pid=None):
    if not pid:
        last = "Visitor" + "".join(chr(97 + int(c, 16)) for c in uuid.uuid4().hex[:8])
        pid = ok(a("frontdesk", "POST", "/patients?confirm_new=true", {"first_name": "Vera", "last_name": last, "dob": "1957-03-14", "insurance_payer_id": "DEMO1", "insurance_member_id": "M123"}))["patient_id"]
        for name, eye, sig in (chart or {}).get("medications", ()):
            ok(a("technician", "POST", f"/patients/{pid}/medications", {"name": name, "eye": eye, "sig": sig}))
            time.sleep(0.002)      # the demo keeps milliseconds: two lines of one millisecond would stand in another order
        for code, text, eye in (chart or {}).get("problems", ()):
            ok(a("provider", "POST", f"/patients/{pid}/problems", {"code": code, "description": text, "eye": eye}))
        for s in (chart or {}).get("allergies", ()):
            ok(a("technician", "POST", f"/patients/{pid}/allergies", {"substance": s}))
    eid = ok(a("provider", "POST", "/encounters", {"patient_id": pid}))["encounter_id"]
    ok(a("technician", "PUT", f"/encounters/{eid}/findings", base))
    return pid, eid


def draft(a, eid, say, dx=()):
    note = ok(a("provider", "POST", f"/encounters/{eid}/process", {"transcript": say}))
    body = {k: note[k] for k in NOTE}
    if not body["billing"]["icd10_codes"]:
        body["billing"] = {**body["billing"], "icd10_codes": list(dx)}
    return note, body


def listed(a, eid, body):
    return a("provider", "POST", f"/encounters/{eid}/medication-list", {**{k: body[k] for k in ("medications", "orders", "follow_up")}, **{k: body["findings"].get(k) for k in ("assessment_text", "plan_text", "refraction_od", "refraction_os")}})


def sign(a, eid, body):
    """Every answer on the way: a refusal, and the signature once what it names is confirmed."""
    out = []
    for _ in range(3):
        status, r = a("provider", "POST", f"/encounters/{eid}/sign", body)
        out.append([status, r])
        if status != 422 or not isinstance(r["detail"], dict) or not r["detail"].get("review"):
            break
        body = {**body, "acknowledgements": body.get("acknowledgements", []) + confirm_items(r["detail"]["review"]["items"])}
    return out


def chart(a, pid):
    p, pick = ok(a("provider", "GET", f"/patients/{pid}")), lambda rows, *keys: sorted(json.dumps([r.get(k) for k in keys], sort_keys=True) for r in rows)
    asked = {k: [v[x] for x in ("none", "holds", "mentioned", "known_none")] for k, v in p["asked"].items()}
    return {"asked": asked, "allergies": [x["substance"] for x in p["allergies"]], "treatments": pick(p["treatments"], "code", "name", "eye", "drug", "lot", "source", "done_on", "va", "iop"), "medications": pick(p["medications"], "name", "eye", "sig", "status", "erx_status", "stopped_reason", "use_kind", "use_words"), "problems": pick(p["problems"], "code", "eye", "status", "ended_reason"),
            "tasks": pick([{**t, "urgent": bool(t.get("urgent")), "detail": t.get("detail") or None, "due_on": t["due_on"] and t["due_on"][:10]} for t in p["tasks"]], "kind", "title", "eye", "role", "status", "due_on", "urgent", "detail"),
            "recalls": pick([{**r, "due_on": r["due_on"][:10]} for r in p["recalls"]], "due_on", "reason", "status")}


def next_visit(a, pid):
    """What the physician is shown when the patient comes back. (The demo's chart checks answer a moment after the page: asked until they are there.)"""
    eid = ok(a("provider", "POST", "/encounters", {"patient_id": pid}))["encounter_id"]
    for _ in range(400):
        c = ok(a("provider", "GET", f"/encounters/{eid}"))["context"]
        if not any(x["id"].startswith("demo:") for x in c["alerts"]):
            break
    return {"asked": {k: v["known_none"] for k, v in c["asked"].items()}, "treatments": [[t["name"], t["eye"], t["drug"]] for t in c["treatments"]], "tasks": sorted(t["title"] for t in c["open_tasks"]), "recalls": sorted(r["due_on"][:10] for r in c["recalls"]), "alerts": c["alerts"], "previous": [[p["plan_text"], p["iop_od"], [n["text"] for n in p["amendments"]]] for p in c["previous"]],
            **{k: [[m["name"], m["eye"], m["sig"]] for m in c[k]] for k in ("medications", "stopped_medications")}, "problems": [[p["code"], p["eye"]] for p in c["problems"]]}


LEFT_OUT = re.compile(r"^(Which drug was given|Drug given|The drug|No drug)|letter to|\bJ\d{4}\b", re.I)      # reasons and tasks about billing the injected drug itself, and letters


def plain(x, key=""):
    """Without what differs from one database to the next: ids, moments, how long it took."""
    if isinstance(x, dict):
        return {k: plain(v, k) for k, v in x.items() if k not in ("structuring_ms", "note_id", "clinic_id", "encounter_id", "claim_id", "fingerprint", "basis", "clearinghouse_ref", "letters", "claim", "charge")}
    if isinstance(x, list):
        return [plain(v) for v in x]
    if isinstance(x, str):
        x = re.sub(r"(?<=\d, )\d{1,2}:\d\d [AP]M\b", "WHEN", x)      # "ordered on Dec 27, 4:24 AM": the two run one after the other, perhaps a minute apart
        x = re.sub(r'; say how the injected drug is billed: [^"\\]*', "", x)      # the demo does not bill the drug (LEFT_OUT)
        return re.sub(r"\d{4}-\d\d-\d\d[T ]\d\d:[\d:.]+(Z|[+-]\d\d:\d\d)?", "WHEN", re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f-]{22}|^u-\w+$|(?<=#\d:)[0-9a-f]{12}$", "ID", x))
    return x


def differences(real, demo, at=""):
    if isinstance(real, dict) and isinstance(demo, dict):
        return [d for k in sorted({*real, *demo}) for d in differences(real.get(k, "(none)"), demo.get(k, "(none)"), f"{at}.{k}")]
    if isinstance(real, list | tuple) and isinstance(demo, list | tuple) and len(real) == len(demo):
        return [d for i, (r, x) in enumerate(zip(real, demo)) for d in differences(r, x, f"{at}[{i}]")]
    return [] if real == demo else [f"{at}\n   server: {json.dumps(real)}\n   demo:   {json.dumps(demo)}"]


def same(both, name, story):
    real, demo = (plain(json.loads(json.dumps(story(a)))) for a in both)
    assert not (found := differences(real, demo)), "\n".join([name, *found])


def test_38_visits_from_dictation_to_signature(both):
    signed = []

    def story(x):
        def run(a):
            pid, eid = new_visit(a, x["chart"], x["base"])
            note, body = draft(a, eid, x["say"], [{"code": c, "description": t, "eye": e} for c, t, e in x["dx"]])
            done = sign(a, eid, body)
            signed.append(done[-1][0] == 200)
            r = done[-1][1]
            if r.get("claim"):
                r["bill"] = [float(r["claim"]["total_charges"]), r["claim"]["cpt_codes"], r["claim"]["icd10_codes"]]
                r["claim_review"] = [w for w in r["claim_review"] if not LEFT_OUT.search(w)]
            return note, done, r.get("bill")
        return run
    for name, x in VISITS.items():
        same(both, name, story(x))
    assert sum(signed) > 60, signed      # both sides of more than 30 visits


STORIES = {   # dictation, chart before, are the questions about the medication list answered with "stopped" (None: nobody was asked), diagnosis
    "a new frequency": ("Plan: increase timolol 0.5% OU to twice daily. Return in 6 weeks.", {"medications": [("timolol 0.5%", "OU", "once daily")]}, True, MILD),
    "stopped in one eye": ("Plan: stop latanoprost left eye. Return in 3 months.", {"medications": [("latanoprost 0.005%", "OU", "qHS")]}, True, MILD),
    "replaced, nobody said": ("Plan: replace timolol with brimonidine 0.2% both eyes twice daily. Return in 3 months.", {"medications": [("timolol 0.5%", "OU", "bid")]}, False, MILD),
    "replaced, the list not shown": ("Plan: start timolol 0.5% OU twice daily. Return in 3 months.", {"medications": [("timolol 0.5%", "OU", "once daily")]}, None, MILD),
    "a stop that names no line": ("Plan: stop the antibiotic drop. Return tomorrow, then in 3 months.", {"medications": [("ofloxacin 0.3%", "OD", "qid")]}, True, MILD),
    "the next stage": ("Plan: continue latanoprost. Return in 3 months.", {"medications": [("latanoprost 0.005%", "OU", "qHS")], "problems": [("H40.1131", MILD["description"], "OU")]}, True, {**MILD, "code": "H40.1132"}),
    "an earlier stage does not replace": ("Plan: observe. Return in 3 months.", {"problems": [("H40.1133", "POAG severe", "OU")]}, True, MILD),
    "warnings overridden, orders": ("Plan: start dorzolamide 2% OU three times daily. Start timolol 0.5% OU twice daily. Refer to cornea right eye urgently. Return in 3 months.",
                                    {"allergies": ["sulfa"], "problems": [("J45.909", "Asthma", "NA")]}, True, MILD),
    "what he takes, nobody pressed": ("He stopped latanoprost himself two months ago because it burned. He takes tamsulosin and metoprolol. Plan: continue latanoprost. Return in 3 months.", {"medications": [("latanoprost 0.005%", "OU", "qHS")]}, True, MILD),
    "an allergy said today": ("Allergic to penicillin. He has asthma. Plan: start artificial tears OU four times daily. Return in 3 months.", {}, True, MILD),
}


@pytest.mark.parametrize("name", STORIES)
def test_what_signing_leaves_behind(both, name):
    say, before, answer, dx = STORIES[name]

    def story(a):
        pid, eid = new_visit(a, before)
        note, body = draft(a, eid, say.replace("Plan:", "Assessment: primary open angle glaucoma both eyes. Plan:"), [dx])
        body["billing"]["icd10_codes"] = [dx]
        status, asked = listed(a, eid, body)
        if answer is not None and status == 200:
            body["medication_list"] = {"shown": asked["shown"], "answers": [{"med_id": q["med_id"], "stop": True} for q in asked["questions"]] if answer else []}
        meds = a("provider", "POST", f"/encounters/{eid}/check-meds", {"medications": [{"name": "timolol 0.5%", "eye": "OU", "sig": "bid"}]})
        done = sign(a, eid, body)
        assert done[-1][0] == 200, done
        return {"note": note, "asked": [status, {k: v for k, v in asked.items() if k != "shown"}], "check": meds, "signed": done, "chart": chart(a, pid), "next": next_visit(a, pid)}
    same(both, name, story)


def test_what_he_takes_pressed_line_by_line(both):
    """Migration 062: the box beside the dictation, the words on the line, the task that ends by itself, and what the next visit says."""
    say = "He stopped latanoprost himself two months ago because it burned. He takes tamsulosin. He uses timolol once a day. Assessment: primary open angle glaucoma both eyes. Plan: observe. Return in 3 months."

    def story(a, press):
        pid, eid = new_visit(a, {"medications": [("latanoprost 0.005%", "OU", "qHS"), ("timolol 0.5%", "OU", "bid")]})
        _, body = draft(a, eid, say, [MILD])
        body["billing"]["icd10_codes"] = [MILD]
        ask = lambda: a("provider", "POST", f"/encounters/{eid}/said-meds", {"note": True, "plan_text": body["findings"].get("plan_text")})      # noqa: E731
        out = [ask()]
        med = {m["name"]: m["med_id"] for m in ok(a("provider", "GET", f"/patients/{pid}"))["medications"]}
        burned, once = "He stopped latanoprost himself two months ago because it burned", "He uses timolol once a day"
        said = lambda r: [r[0], r[1]["detail"] if r[0] >= 400 else {k: r[1].get(k) for k in ("name", "eye", "status", "use_kind", "use_words", "use_on")}]      # noqa: E731   # the demo's rows leave empty columns out
        if press:
            out += [said(x) for x in (a("provider", "POST", f"/medications/{med['latanoprost 0.005%']}/use", {"kind": "not using", "words": burned, "encounter_id": eid}),
                    a("provider", "POST", f"/medications/{med['latanoprost 0.005%']}/use", {"kind": "differently", "words": "something else"}),
                    a("provider", "POST", f"/medications/{med['timolol 0.5%']}/use", {"kind": "differently", "words": once, "encounter_id": eid}),
                    *[a("provider", "POST", f"/patients/{pid}/medications", {"name": "Tamsulosin", "eye": "NA", "unless_listed": True}) for _ in range(2)])] + [ask()]
        body["medication_list"] = {"shown": ok(listed(a, eid, body))["shown"], "answers": []}
        done = sign(a, eid, body)
        assert done[-1][0] == 200, done
        out += [done, chart(a, pid), next_visit(a, pid)]
        if not press:      # the technician does it afterwards: the task ends by itself
            ok(a("technician", "POST", f"/medications/{med['latanoprost 0.005%']}/stop", {"reason": "burned"}))
            ok(a("technician", "POST", f"/patients/{pid}/medications", {"name": "Tamsulosin 0.4 mg", "eye": "NA", "sig": "daily"}))
            out += [chart(a, pid), said(a("technician", "POST", f"/medications/{med['timolol 0.5%']}/use", {"kind": "differently", "words": once})), chart(a, pid)]
        return out
    for press in (True, False):
        same(both, f"pressed: {press}", lambda a: story(a, press))      # noqa: B023


def test_a_prescription_changed_again_and_stopped_on_the_chart(both):
    def story(a):
        pid, eid = new_visit(a)
        for say in ("Plan: start timolol 0.5% OU once daily. Return in 1 week.", "Plan: timolol 0.5% OU twice daily. Return in 6 weeks."):
            _, body = draft(a, eid, "Assessment: primary open angle glaucoma both eyes. " + say, [MILD])
            body["billing"]["icd10_codes"] = [MILD]
            body["medication_list"] = {"shown": ok(listed(a, eid, body))["shown"], "answers": []}
            assert sign(a, eid, body)[-1][0] == 200
            first = chart(a, pid)
            _, eid = new_visit(a, pid=pid)
        line = next(m for m in ok(a("provider", "GET", f"/patients/{pid}"))["medications"] if m["status"] == "active")
        ok(a("technician", "POST", f"/medications/{line['med_id']}/stop", {"reason": "patient quit"}))
        return first, chart(a, pid), next_visit(a, pid)
    same(both, "changed and stopped", story)


@pytest.mark.parametrize("sent", [False, True])
@pytest.mark.parametrize("name", ["the other eye later", "listed twice, the signed one stopped", "listed twice, the typed one stopped", "changed, then stopped"])
def test_what_the_pharmacy_must_hear_when_a_signed_medicine_is_stopped(both, name, sent):
    def story(a):
        pid, seen = new_visit(a)[0], []
        _, body = draft(a, eid := ok(a("provider", "GET", f"/patients/{pid}"))["encounters"][0]["encounter_id"], "Assessment: primary open angle glaucoma both eyes. Plan: start timolol 0.5% OU twice daily. Return in 6 weeks.", [MILD])
        body["billing"]["icd10_codes"] = [MILD]
        assert sign(a, eid, body)[-1][0] == 200
        if sent:
            task = next(t for t in ok(a("technician", "GET", "/tasks")) if t["patient_id"] == pid and t["kind"] == "rx")
            ok(a("technician", "POST", f"/tasks/{task['task_id']}/done", {"resolution": "called in", "outcome": "done"}))
        if "twice" in name:
            ok(a("technician", "POST", f"/patients/{pid}/medications", {"name": "timolol 0.5%", "eye": "OU", "sig": "twice daily"}))
        else:
            _, eid = new_visit(a, pid=pid)
            say = "stop timolol left eye." if name.startswith("the other") else "timolol 0.5% OU once daily."
            _, body = draft(a, eid, f"Assessment: primary open angle glaucoma both eyes. Plan: {say} Return in 6 weeks.", [MILD])
            body["billing"]["icd10_codes"] = [MILD]
            asked = ok(listed(a, eid, body))
            body["medication_list"] = {"shown": asked["shown"], "answers": [{"med_id": q["med_id"], "stop": True} for q in asked["questions"]]}
            assert sign(a, eid, body)[-1][0] == 200
            seen.append(chart(a, pid))
        for first in ("source", None):      # then every line that is left
            lines = [m for m in ok(a("provider", "GET", f"/patients/{pid}"))["medications"] if m["status"] == "active"]
            if first and "typed" in name:
                lines = [m for m in lines if m["source"] != "signed visit"]
            elif first and "twice" in name:
                lines = [m for m in lines if m["source"] == "signed visit"]
            if lines:
                ok(a("technician", "POST", f"/medications/{lines[0]['med_id']}/stop", {"reason": "patient quit"}))
                seen.append(chart(a, pid))
        return seen, next_visit(a, pid)
    same(both, name, story)


@pytest.mark.parametrize("closed", [None, "done", "not-done"])
def test_refills_ordered_at_a_visit(both, closed):
    """"Refill all drops", "same plan": the rows, the tasks of signing, and what is heard when a refilled line is stopped later (backend/app/same_again.py)."""
    def story(a):
        pid, eid = new_visit(a, {"medications": [("latanoprost 0.005%", "OU", "at bedtime"), ("timolol 0.5%", "OD", "twice daily")]})
        seen = []

        def visit(say, pick, stop=()):
            _, body = draft(a, eid, say, [MILD])
            body["billing"]["icd10_codes"] = [MILD]
            saved = ok(a("provider", "PUT", f"/encounters/{eid}/physician-draft", {"source_draft_version": body["draft_version"], "expected_revision": 0, "request_id": str(uuid.uuid4()),
                                                                                  "content": {**{k: body[k] for k in ("findings", "billing", "orders", "medications", "follow_up")}, "fulfilled_recalls": []}, "review_decisions": []}))
            body["working_revision"] = saved["working"]["revision"]
            again = next((i["again"] for i in saved["review"]["items"] if i.get("again")), None)
            for r in pick and again["rows"]:
                if r["on"]:
                    if "med" in r:
                        body["medications"].append(r["med"])
                    if "order" in r:
                        body["orders"].append(r["order"])
                    body["follow_up"] = r.get("follow_up", body["follow_up"])
            asked = ok(listed(a, eid, body))
            meds = {m["med_id"]: m["name"] for m in ok(a("provider", "GET", f"/patients/{pid}"))["medications"]}
            body["medication_list"] = {"shown": asked["shown"], "answers": [{"med_id": q["med_id"], "stop": True} for q in asked["questions"] if meds[q["med_id"]].split()[0] in stop]}
            done = sign(a, eid, body)
            assert done[-1][0] == 200, done
            seen.append([again, {k: v for k, v in asked.items() if k != "shown"}, done, chart(a, pid)])
        visit("Assessment: primary open angle glaucoma both eyes. Plan: Refill all drops. OCT optic nerve both eyes next visit. Return in 4 months.", True)
        if closed:
            for t in sorted((t for t in ok(a("technician", "GET", "/tasks")) if t["patient_id"] == pid and t["title"].startswith("Refill")), key=lambda t: t["title"]):
                ok(a("technician", "POST", f"/tasks/{t['task_id']}/done", {"resolution": "called in", "outcome": closed}))
            seen.append(chart(a, pid))
        _, eid = new_visit(a, pid=pid)
        visit("Assessment: primary open angle glaucoma both eyes. Plan: Same plan as last time.", True)
        _, eid = new_visit(a, pid=pid)
        visit("Assessment: primary open angle glaucoma both eyes. Plan: Stop timolol. Refill the rest. Return in 4 months.", True, ("timolol",))
        line = next(m for m in ok(a("provider", "GET", f"/patients/{pid}"))["medications"] if m["status"] == "active")
        ok(a("technician", "POST", f"/medications/{line['med_id']}/stop", {"reason": "patient quit"}))
        # the demo's physician is a doctor by name, and it does not write down who closed a task
        return json.loads(re.sub(r" \(closed by [^)]*\)", "", json.dumps([seen, chart(a, pid), next_visit(a, pid)]).replace("Dr. Demo Provider", "Demo Provider")))
    same(both, f"refills {closed}", story)


def test_a_refill_that_does_not_come_and_one_beside_an_open_prescription(both):
    """The tasks around a refill in the demo: a new prescription that is not called in yet, the call to the patient (put off for three days at most) that reaches nobody, and the pharmacy that cannot be reached."""
    def story(a):
        pid, eid = new_visit(a, {"medications": [("latanoprost 0.005%", "OU", "at bedtime")]})
        seen = []
        # by title: the refills of one signing have the same moment in the database, so which of them it lists first is chance
        task = lambda role, title: min((t for t in ok(a(role, "GET", "/tasks")) if t["patient_id"] == pid and t["title"].startswith(title)), key=lambda t: t["title"])      # noqa: E731
        close = lambda role, t, outcome, **more: a(role, "POST", f"/tasks/{t['task_id']}/done", {"resolution": "tried", "outcome": outcome, **more})      # noqa: E731

        def visit(say, meds):
            _, body = draft(a, eid, say, [MILD])
            body["billing"]["icd10_codes"], body["medications"] = [MILD], meds
            saved = ok(a("provider", "PUT", f"/encounters/{eid}/physician-draft", {"source_draft_version": body["draft_version"], "expected_revision": 0, "request_id": str(uuid.uuid4()),
                                                                                  "content": {**{k: body[k] for k in ("findings", "billing", "orders", "medications", "follow_up")}, "fulfilled_recalls": []}, "review_decisions": []}))
            body["working_revision"] = saved["working"]["revision"]
            again = next((i["again"] for i in saved["review"]["items"] if i.get("again")), None)
            body["medications"] = meds + [r["med"] for r in again["rows"]] if again else meds
            body["medication_list"] = {"shown": ok(listed(a, eid, body))["shown"], "answers": []}
            done = sign(a, eid, body)
            assert done[-1][0] == 200, done
            seen.append([again, chart(a, pid)])
        visit("Assessment: primary open angle glaucoma both eyes. Plan: Start dorzolamide 2% twice daily right eye. Return in 4 months.", [{"name": "Dorzolamide 2%", "eye": "OD", "sig": "twice daily"}])
        _, eid = new_visit(a, pid=pid)
        visit("Assessment: primary open angle glaucoma both eyes. Plan: Refill all drops. Return in 4 months.", [])
        ok(close("technician", task("technician", "Refill"), "waiting", check_on=(dt.date.today() + dt.timedelta(days=5)).isoformat()))      # it may be at the pharmacy already
        for m in ok(a("provider", "GET", f"/patients/{pid}"))["medications"]:
            ok(a("provider", "POST", f"/medications/{m['med_id']}/stop", {"reason": "stings"}))
        call = task("frontdesk", "Tell the patient")
        seen.append(close("frontdesk", call, "waiting", check_on=(dt.date.today() + dt.timedelta(days=5)).isoformat())[0])
        ok(close("frontdesk", call, "waiting", check_on=(dt.date.today() + dt.timedelta(days=2)).isoformat()))
        ok(close("frontdesk", call, "not-done"))
        ok(close("technician", task("technician", med_list.NOT_WANTED), "not-done"))
        seen.append(chart(a, pid))
        return json.loads(re.sub(r" \(closed by [^)]*\)", "", json.dumps([seen, next_visit(a, pid)]).replace("Dr. Demo Provider", "Demo Provider").replace("Fran Front", "Demo Front").replace("Tia Tech", "Demo Tech")))
    same(both, "a refill that does not come", story)


def test_an_allergy_recorded_after_the_visit_ends_its_reminder(both):
    def story(a):
        pid, eid = new_visit(a)
        _, body = draft(a, eid, "Allergic to sulfa. Assessment: primary open angle glaucoma both eyes. Plan: observe. Return in 3 months.", [MILD])
        assert sign(a, eid, body)[-1][0] == 200
        before = chart(a, pid)
        ok(a("technician", "POST", f"/patients/{pid}/allergies", {"substance": "Sulfa"}))
        after = chart(a, pid)
        assert before != after
        return before, after
    same(both, "reminder", story)


def test_a_diagnosis_signed_later_ends_the_reminder_about_it(both):
    asthma = {"code": "J45.909", "description": "Asthma", "eye": "NA"}

    def story(a):
        pid, seen = None, []
        for say, dx in (("He has asthma. ", [MILD]), ("", [MILD, asthma])):
            pid, eid = new_visit(a, pid=pid)
            _, body = draft(a, eid, say + "Assessment: primary open angle glaucoma both eyes. Plan: observe. Return in 3 months.", dx)
            body["billing"]["icd10_codes"] = dx
            assert sign(a, eid, body)[-1][0] == 200
            seen.append(chart(a, pid))
        assert any("sthma" in t and '"open"' in t for t in seen[0]["tasks"]) and not any("sthma" in t and '"open"' in t for t in seen[1]["tasks"]), seen
        return seen
    same(both, "reminder", story)


def test_a_diagnosis_entered_by_mistake_gives_back_the_one_it_replaced(both):
    worse = {**MILD, "code": "H40.1132", "description": "Primary open-angle glaucoma, bilateral, moderate stage"}

    def story(a):
        pid, eid = new_visit(a, {"problems": [("H40.1131", MILD["description"], "OU")]})
        _, body = draft(a, eid, "Assessment: primary open angle glaucoma both eyes, moderate stage. Plan: observe. Return in 3 months.", [worse])
        body["billing"]["icd10_codes"] = [worse]
        assert sign(a, eid, body)[-1][0] == 200
        line = next(p for p in ok(a("provider", "GET", f"/patients/{pid}"))["problems"] if p["code"] == worse["code"])
        end = {"outcome": "mistake", "reason": "wrong stage"}
        refused = a("technician", "POST", f"/problems/{line['problem_id']}/end", end)[0]
        ok(a("provider", "POST", f"/problems/{line['problem_id']}/end", end))
        return refused, chart(a, pid), next_visit(a, pid)
    same(both, "mistake", story)


def test_a_diagnosis_the_staff_typed_belongs_to_the_physician_once_signed(both):
    def story(a):
        pid, eid = new_visit(a)
        bad = a("technician", "POST", f"/patients/{pid}/problems", {"description": "x", "code": "bad"})[0], a("technician", "POST", f"/patients/{pid}/medications", {"name": ""})[0]
        line = ok(a("technician", "POST", f"/patients/{pid}/problems", {"code": MILD["code"], "description": MILD["description"], "eye": "OU"}))
        _, body = draft(a, eid, "Assessment: primary open angle glaucoma both eyes. Plan: observe. Return in 3 months.", [MILD])
        body["billing"]["icd10_codes"] = [MILD]
        assert sign(a, eid, body)[-1][0] == 200
        return bad, a("technician", "POST", f"/problems/{line['problem_id']}/end", {"outcome": "resolved", "reason": "gone"})[0], chart(a, pid)
    same(both, "typed", story)
    seeded = ok(both[1]("technician", "GET", "/patients/p0"))["problems"][0]        # the demo's own patients: theirs were signed too
    assert both[1]("technician", "POST", f"/problems/{seeded['problem_id']}/end", {"outcome": "mistake", "reason": "test"})[0] == 403


def test_no_known_allergies_until_one_is_dictated(both):
    def story(a):
        pid, eid = new_visit(a)
        for name in ("allergies", "medications"):
            ok(a("technician", "POST", f"/patients/{pid}/asked", {"list": name, "shown": []}))
        seen = [chart(a, pid)]
        for say in ("No known allergies. ", "Allergic to penicillin. ", "He is allergic to penicillin. "):
            _, body = draft(a, eid, say + "Assessment: primary open angle glaucoma both eyes. Plan: observe. Return in 3 months.", [MILD])
            seen.append(chart(a, pid))
            body["billing"]["icd10_codes"] = [MILD]
            assert sign(a, eid, body)[-1][0] == 200
            seen.append(next_visit(a, pid))
            _, eid = new_visit(a, pid=pid)
        assert seen[2]["asked"]["allergies"] and not seen[4]["asked"]["allergies"], seen
        return seen, chart(a, pid)
    same(both, "asked", story)


def test_the_drug_nobody_named(both):
    def story(a):
        pid, eid = new_visit(a, {"allergies": ["faricimab"]})
        _, body = draft(a, eid, "Macula OD subretinal fluid. Intravitreal injection OD today, tolerated well. Assessment: wet AMD OD. Plan: return in 4 weeks.", [WET])
        body["billing"]["icd10_codes"] = [WET]
        assert sign(a, eid, body)[-1][0] == 200
        t = ok(a("provider", "GET", f"/patients/{pid}"))["treatments"][0]["treatment_id"]
        fill = lambda drug: a("technician", "POST", f"/treatments/{t}/fill", {"drug": drug})[0]
        out = fill("unknown"), chart(a, pid), fill("faricimab"), fill("Eylea"), chart(a, pid)
        assert "Drug warning after the injection" in json.dumps(out[-1]), out[-1]
        return out
    same(both, "drug", story)


def test_a_drug_given_today_the_patient_is_allergic_to(both):
    """The check of what goes into the eye today: in the draft, while the drug is chosen, at the signature and on the list of the next visit."""
    def story(a):
        pid, eid = new_visit(a, {"allergies": ["Eylea", "iodine"], "medications": [("brimonidine 0.2%", "OU", "bid"), ("phenelzine 15 mg", "NA", "tid")]})
        note, body = draft(a, eid, "Macula OD subretinal fluid. Eylea injection OD today, tolerated well. Assessment: wet AMD OD. Plan: return in 4 weeks.", [WET])
        body["billing"]["icd10_codes"] = [WET]
        body["treatments"] = [{"code": "67028", "eye": "OD", "drug": "Eylea", "lot": None}]
        warned = a("provider", "POST", f"/encounters/{eid}/check-meds", {"medications": [], "procedures": body["billing"]["procedures"], "treatments": body["treatments"], "diagnoses": [WET]})
        assert ":given:" in json.dumps(warned)
        done = sign(a, eid, body)
        assert done[0][0] == 422 and done[-1][0] == 200, done
        done[-1][1]["claim_review"] = []              # the demo does not bill the drug (LEFT_OUT)
        before, then = chart(a, pid), next_visit(a, pid)
        assert not any("overridden" in t for t in before["tasks"]) and "On the medication list: " in json.dumps(then), before      # it is in the eye: nothing to hold back; brimonidine beside an MAO inhibitor
        return note, warned, done, [{**x, "tasks": [t for t in x["tasks"] if "laim" not in t]} for x in (before, then)]
    same(both, "given", story)


def test_a_corrected_birthday_is_checked_again(both):
    """brimonidine is ruled out under two years of age: the warnings on the chart must follow the birthday, not an answer kept from before."""
    def story(a):
        pid, _ = new_visit(a, {"medications": [("brimonidine 0.2%", "OU", "bid")]})
        first = next_visit(a, pid)
        p = ok(a("frontdesk", "GET", f"/patients/{pid}"))
        was, born = {**{k: p[k] for k in ("first_name", "last_name", "dob")}, "sex": p.get("sex") or "U"}, str(dt.date.today() - dt.timedelta(days=300))
        ok(a("frontdesk", "POST", f"/patients/{pid}/correct", {**was, "dob": born, "was": was, "reason": "typed the wrong year", "confirm": True}))
        then = next_visit(a, pid)
        assert "under 2 years" not in json.dumps(first) and "under 2 years" in json.dumps(then)
        return first, then
    same(both, "birthday", story)


def test_two_allergies_to_one_drug_and_a_lot_number_typed_at_the_same_moment(both):
    real, demo = both

    def story(a):
        pid, eid = new_visit(a, {"allergies": ["Avastin", "bevacizumab"]})
        _, body = draft(a, eid, "Macula OD subretinal fluid. Intravitreal injection OD today, tolerated well. Assessment: wet AMD OD. Plan: return in 4 weeks.", [WET])
        body["billing"]["icd10_codes"] = [WET]
        assert sign(a, eid, body)[-1][0] == 200
        t = ok(a("provider", "GET", f"/patients/{pid}"))["treatments"][0]["treatment_id"]
        fills = [("technician", "POST", f"/treatments/{t}/fill", b) for b in ({"drug": "Avastin 1.25 mg"}, {"lot": "A1"})]
        both_saved = demo.together(*fills) if a is demo else [a(*f) for f in fills]
        assert [s for s, _ in both_saved] == [200, 200], both_saved
        return chart(a, pid)
    same(both, "two allergies", story)


def test_what_the_front_desk_and_billing_see_of_a_chart(both):
    def story(a):
        pid, eid = new_visit(a, {"allergies": ["sulfa"], "problems": [("H40.1131", "POAG", "OU")]})
        _, body = draft(a, eid, "Assessment: primary open angle glaucoma both eyes. Plan: OCT optic nerve next visit. Return in 3 months.", [MILD])
        body["billing"]["icd10_codes"] = [MILD]
        assert sign(a, eid, body)[-1][0] == 200
        out = []
        for who in ("frontdesk", "biller"):
            p = ok(a(who, "GET", f"/patients/{pid}"))
            out.append([sorted(p["sections"]), {k: k in p for k in ("problems", "notes", "treatments", "claims", "allergies", "recalls")}, sorted(t["title"] for t in p["tasks"]), ["chief_complaint" in e for e in p["encounters"]],
                        [a(who, *call)[0] for call in (("GET", f"/encounters/{eid}"), ("GET", "/encounters"), ("POST", f"/patients/{pid}/problems", {"description": "x"}))]])
        return out
    same(both, "sections", story)


def test_what_the_technician_types(both):
    def story(a):
        out = []
        for typed in ({"va_sc_od": "cf@3'", "iop_od": "5.0"}, {"va_sc_od": "20/25-2", "va_cc_os": "hm", "iop_os": "14"}, {"va_sc_od": "20/5"}, {"iop_od": "140"}, {"iop_od": "abc"}, {"cornea_od": "clear"}, {"va_cc_od": "CF at 30 cm", "visual_fields_od": "full"},
                      {"refraction_od": "-2.25-0.50x90 add 2", "refraction_os": "plano"}, {"refraction_od": "-2.25 -0.50 x 190"}):
            _, eid = new_visit(a)
            status, f = a("technician", "PUT", f"/encounters/{eid}/findings", typed)
            out.append([status, {k: f.get(k) for k in typed} if status == 200 else None])
        return out
    same(both, "typed", story)


def test_glasses_measurements(both):
    """Dictated numbers are a question with lines to press; what was pressed stands beside the boxes at the next visit."""
    def story(a):
        pid, eid = new_visit(a)
        note, body = draft(a, eid, "MRx OD -2.25 -0.50 x 090 20/20, OS -1.75 DS 20/20. Assessment: glaucoma suspect both eyes. Plan: return in 1 year.", [MILD])
        body["billing"]["icd10_codes"] = [MILD]
        body["findings"] = {**body["findings"], "refraction_od": "-2.25 -0.50 x 090 20/20", "refraction_os": "-1.75 sphere 20/20"}
        asked = ok(listed(a, eid, body))              # the signing window: the server offers a prescription, the demo has none (LEFT_OUT)
        assert bool(asked["glasses"]) == isinstance(a, Real), asked
        body["medication_list"] = {"shown": asked["shown"], "answers": []}
        done = sign(a, eid, body)
        assert done[-1][0] == 200, done
        again = ok(a("provider", "POST", "/encounters", {"patient_id": pid}))["encounter_id"]
        last = ok(a("provider", "GET", f"/encounters/{again}"))["context"]["last_refraction"]
        assert last["od"] == "-2.25 -0.50 x 090 20/20" and "refraction" in json.dumps(note["review"])
        return {"note": note, "signed": done, "last": last}
    same(both, "glasses", story)


def test_the_patient_who_comes_back_unchanged(both):
    def story(a):
        pid, eid = new_visit(a, {"problems": [("H40.1132", "Primary open-angle glaucoma, bilateral, moderate stage", "OU")]})
        _, body = draft(a, eid, "Cornea clear both eyes. Lens 2+ nuclear sclerosis right eye. Macula flat both eyes. Cup to disc 0.6 both eyes. Assessment: primary open angle glaucoma both eyes. Plan: observe. Return in 4 months.", [MILD])
        first = sign(a, eid, body)[-1][0]
        _, eid = new_visit(a, pid=pid)
        _, body = draft(a, eid, "Exam unchanged from last visit except cup to disc right eye 0.7. Assessment: primary open angle glaucoma both eyes. Plan: observe. Return in 4 months.", [MILD])
        r = ok(a("provider", "PUT", f"/encounters/{eid}/physician-draft", {"expected_revision": 0, "source_draft_version": 1, "content": {k: body[k] for k in NOTE[1:]}, "review_decisions": [], "request_id": str(uuid.uuid4())}))
        item = next(i for i in r["review"]["items"] if i["field"] == "findings[unchanged]")
        item["last"].pop("provider")                              # the demo's physician has another name
        for x in item["lines"]:
            for e in ("od", "os") if x["eye"] == "OU" else (x["eye"].lower(),):
                body["findings"][f"{x['structure']}_{e}"] = x["words"]
        ok(a("provider", "PUT", f"/encounters/{eid}/physician-draft", {"expected_revision": 1, "source_draft_version": 1, "content": {k: body[k] for k in NOTE[1:]}, "review_decisions": [], "request_id": str(uuid.uuid4())}))
        done = sign(a, eid, {**body, "working_revision": 2})[-1]
        _, eid = new_visit(a, pid=pid)
        c = ok(a("provider", "GET", f"/encounters/{eid}"))["context"]["last_exam"]
        return first, item, done[0], {k: c[k] for k in ("findings", "since", "amended")}, ok(a("provider", "POST", "/diagnosis-codes", {"assessment": "primary open angle glaucoma both eyes", "problems": [{"code": "H40.1132", "description": "", "eye": "OU"}]}))
    same(both, "comes back unchanged", story)
    last = story(both[0])
    assert last[1]["lines"] and last[2] == 200 and last[3]["since"]["cornea_od"] and "optic_nerve_od" not in last[3]["since"] and last[4]["codes"][0]["code"] == "H40.1132"


def test_words_added_to_an_edited_note(both):
    def story(a):
        first = "Cornea clear both eyes. Lens OD 2+ NS. Assessment: glaucoma suspect OU. Plan: continue latanoprost. Return in 6 months."
        _, eid = new_visit(a, {"medications": [("latanoprost 0.005%", "OU", "qHS")]})
        note, body = draft(a, eid, first)
        mine = {k: body[k] for k in NOTE[1:]} | {"findings": {**body["findings"], "lens_od": "1+ NS"}}
        save = lambda at: a("provider", "PUT", f"/encounters/{eid}/physician-draft", {"expected_revision": at, "source_draft_version": 1, "content": mine, "review_decisions": [], "request_id": str(uuid.uuid4())})  # noqa: E731
        out = [save(0), a("provider", "POST", f"/encounters/{eid}/add-words", {"transcript": first + " Macula flat both eyes. Lens OD 3+ NS. Start timolol 0.5% OU twice daily.", "draft_version": 1, "working_revision": 1})]
        out += [a("provider", "GET", f"/encounters/{eid}/physician-draft"), save(0)]
        assert [x[0] for x in out] == [200, 200, 200, 409]
        return out
    same(both, "added words", story)


def test_a_new_note_keeps_what_the_physician_corrected(both):
    """The timolol corrected to the left eye and the follow-up changed, one more finding, a new note: both come back; and the same with words that speak against one of them."""
    def story(a):
        _, eid = new_visit(a)
        first = "Lids normal both eyes. Cornea clear both eyes. Assessment: glaucoma both eyes, mild. Plan: observe. Start timolol 0.5% twice daily both eyes. Return in 4 months."
        note = ok(a("provider", "POST", f"/encounters/{eid}/process", {"transcript": first}))
        content = {**{k: note[k] for k in NOTE[1:]}, "follow_up": "Return in 6 months", "medications": [{**m, "eye": "OS"} for m in note["medications"]]}
        out = [a("provider", "PUT", f"/encounters/{eid}/physician-draft", {"source_draft_version": 1, "expected_revision": 0, "request_id": str(uuid.uuid5(uuid.NAMESPACE_URL, eid)), "content": content, "review_decisions": []})]
        out.append(a("provider", "POST", f"/encounters/{eid}/process", {"transcript": first, "working_revision": 7}))      # not the note on the screen
        for k, more in enumerate((" Pupils round and reactive both eyes.", " Timolol both eyes twice daily.")):
            out.append(a("provider", "POST", f"/encounters/{eid}/process", {"transcript": first + more, "working_revision": k + 1}))
            assert ok(out[-1])["kept"]["working"]["revision"] == k + 2
        return [*out, a("provider", "GET", f"/encounters/{eid}/physician-draft")]
    same(both, "a new note after corrections", story)


def test_instructions_pressed_at_the_assistant(both):
    """Before the note, after it, and when the note is made again (backend/app/told.py)."""
    def story(a):
        words = "Cornea clear both eyes. Assessment: glaucoma suspect OU. Plan: continue latanoprost. Order OCT macula, right eye. Return in 6 weeks."
        pid, eid = new_visit(a, {"medications": [("latanoprost 0.005%", "OU", "qHS")]})
        out = [a("provider", "POST", f"/encounters/{eid}/process", {"transcript": words, "told": ["Order OCT macula, right eye.", "Return in 6 weeks."]})]
        note = ok(out[0])
        assert note["told"] and note["orders"] and "Order OCT" not in note["transcript"]
        out.append(a("provider", "POST", f"/encounters/{eid}/told", {"words": "Prescribe timolol 0.5% twice a day right eye.", **{k: note[k] for k in ("orders", "medications", "follow_up")}}))
        row = ok(out[1])["rows"][0]
        content = {**{k: note[k] for k in NOTE[1:]}, "medications": [*note["medications"], {k: row[k] for k in ("name", "eye", "sig")}], "told": [*note["told"], "Prescribe timolol 0.5% twice a day right eye."]}
        out.append(a("provider", "PUT", f"/encounters/{eid}/physician-draft", {"expected_revision": 0, "source_draft_version": 1, "content": content, "review_decisions": [], "request_id": str(uuid.uuid4())}))
        out.append(a("provider", "POST", f"/encounters/{eid}/process", {"transcript": note["transcript"] + " Macula flat both eyes."}))
        assert len(ok(out[-1])["told"]) == 3
        return out
    same(both, "told the assistant", story)


def test_a_fact_told_to_the_assistant(both):
    """backend/app/told_facts.py: what one press would enter, the same words once it stands on the list, and a note made anew that keeps them."""
    def story(a):
        words = "Cornea clear both eyes. Assessment: dry eye both eyes. Plan: warm compresses. Return in 6 weeks."
        pid, eid = new_visit(a, {"allergies": ["sulfa"]})
        note = ok(a("provider", "POST", f"/encounters/{eid}/process", {"transcript": words}))
        out = [a("provider", "POST", f"/encounters/{eid}/fact", {"words": w}) for w in ("He is allergic to brimonidine, it gave him red eyes.", "He is allergic to sulfa.", "He has asthma.", "His mother has asthma.", "Is he allergic to penicillin?")]
        assert [len(ok(x)["rows"]) for x in out] == [1, 0, 1, 0, 0]
        said = "He is allergic to brimonidine, it gave him red eyes."
        out.append(a("provider", "POST", f"/encounters/{eid}/check-meds", {"medications": [{"name": "brimonidine", "eye": "OD", "sig": "twice a day"}], "told": [said]}))
        assert any(x["severity"] == "stop" for x in ok(out[-1]))
        out.append(a("provider", "PUT", f"/encounters/{eid}/physician-draft", {"expected_revision": 0, "source_draft_version": 1, "content": {**{k: note[k] for k in NOTE[1:]}, "told": [said]}, "review_decisions": [], "request_id": str(uuid.uuid4())}))
        out.append(a("provider", "POST", f"/encounters/{eid}/process", {"transcript": words + " Macula flat both eyes."}))
        return out
    same(both, "a fact told to the assistant", story)


def test_a_plan_saved_and_used_at_the_next_patient(both):
    """backend/app/own_plans.py: kept, listed, used beside another chart, renamed, replaced, deleted."""
    def story(a):
        body = lambda n: {**{k: n[k] for k in ("orders", "medications", "follow_up")}, "plan_text": n["findings"]["plan_text"], "assessment_text": n["findings"]["assessment_text"]}      # noqa: E731
        say = ("Cornea with 2 plus punctate staining both eyes. Assessment: dry eye syndrome both eyes. Plan: start Restasis one drop twice a day both eyes. Start erythromycin ointment at bedtime both eyes. "
               "Warm compresses twice a day. Order meibography both eyes. Return in 6 weeks.")
        _, one = new_visit(a)
        note = ok(a("provider", "POST", f"/encounters/{one}/process", {"transcript": say}))
        note["medications"] = [{"name": "Restasis", "eye": "OU", "sig": "one drop twice a day"}, {"name": "erythromycin ointment", "eye": "OU", "sig": "at bedtime"}]      # as pressed by the physician
        out = [a("provider", "GET", "/own-plans"), a("provider", "POST", f"/encounters/{one}/keep-plan", body(note))]
        assert len(ok(out[1])["rows"]) == 5
        rows = [{k: v for k, v in r.items() if k not in ("label", "tick")} for r in out[1][1]["rows"]]
        keep = lambda **k: a("provider", "POST", "/own-plans", {"encounter_id": one, "name": "my dry eye plan", "rows": rows, **k})      # noqa: E731
        out += [keep(), keep(), keep(name="Wet eyes", rows=[{"list": "plan", "text": "Tell her daughter."}])]
        out += [keep(replaces=out[3][1]["detail"]["plan_id"]), a("provider", "GET", "/own-plans")]
        plan = ok(out[-1])[0]["plan_id"]
        _, two = new_visit(a, {"medications": [("Restasis 0.05%", "OU", "BID")], "allergies": ["erythromycin"]})
        use = lambda **k: a("provider", "POST", f"/encounters/{two}/use-plan", {"plan_id": plan, "eye": "OU", "transcript": "Return in 3 months.", **k})      # noqa: E731
        out.append(use())
        assert len(ok(out[-1])["out"]) == 2 and any(r["said"] for r in out[-1][1]["rows"])
        note = ok(a("provider", "POST", f"/encounters/{two}/process", {"transcript": "Cornea clear both eyes. Assessment: dry eye syndrome both eyes."}))
        out.append(use(transcript="", **body(note)))
        got = [r for r in ok(out[-1])["rows"] if r["tick"]]
        content = {**{k: note[k] for k in NOTE[1:]}, "orders": [{k: r["row"][k] for k in ("kind", "title", "eye")} for r in got if r["row"]["list"] == "orders"], "told": [r["told"] for r in got]}
        assert content["orders"]
        out.append(a("provider", "PUT", f"/encounters/{two}/physician-draft", {"expected_revision": 0, "source_draft_version": 1, "content": content, "review_decisions": [], "request_id": str(uuid.uuid4())}))
        out += [a("provider", "POST", f"/own-plans/{plan}/rename", {"name": "Dry eye, step 2"}), a("provider", "GET", "/own-plans"), a("provider", "POST", f"/own-plans/{plan}/remove", {}), a("provider", "GET", "/own-plans"), use()]
        assert out[-1][0] == 404 and ok(out[-2]) == []
        return out
    same(both, "a doctor's own plan", story)


def test_corrections_of_the_finished_note(both):
    """backend/app/corrections.py: a row for the note, and none for an instruction about a drug on the list."""
    def story(a):
        pid, eid = new_visit(a, {"medications": [("timolol 0.5%", "OU", "BID")]})
        note = ok(a("provider", "POST", f"/encounters/{eid}/process", {"transcript": "Macula flat both eyes. Assessment: glaucoma both eyes, mild. Plan: Order OCT optic nerve both eyes. Return in 4 months."}))
        out = [a("provider", "POST", f"/encounters/{eid}/correct", {"words": w, "note": {k: note[k] for k in NOTE[1:]}}) for w in ("Cancel the OCT.", "Return in 3 months instead.", "Stop timolol.")]
        assert [len(ok(x)["found"]) for x in out] == [1, 1, 0]
        return out
    same(both, "corrections", story)


def test_a_note_for_the_next_visit(both):
    """Said at one visit, shown at the next until Done; the allergy in one counts in the drug check and is not forgotten with Done (app/next_time.py)."""
    def story(a):
        said = ["do gonioscopy", "he told me he is allergic to sulfa", "hates the chin rest"]
        ids = [str(uuid.uuid4()) for _ in said]
        rows = lambda r: [r[0], [{k: v for k, v in n.items() if k not in ("next_id", "written_at", "by", "ended_by_name")} for n in r[1]["next_time"]] if r[0] == 200 else r[1]["detail"] if isinstance(r[1]["detail"], str) else r[1]["detail"]["message"]]      # noqa: E731
        press = lambda n, do, eid, role="provider": rows(a(role, "POST", f"/next-time/{ids[n]}", {"do": do, "encounter_id": eid}))      # noqa: E731
        at = lambda eid: rows((200, ok(a("provider", "GET", f"/encounters/{eid}"))["context"]))      # noqa: E731
        pid, eid = new_visit(a)
        out = [rows(a("provider", "POST", f"/encounters/{eid}/next-time", {"next_id": i, "words": w})) for i, w in zip(ids, said)]
        out += [rows(a("provider", "POST", f"/encounters/{eid}/next-time", {"next_id": str(uuid.uuid4()), "words": "Do gonioscopy."})), press(2, "take back", eid)]
        out.append(ok(a("provider", "POST", f"/encounters/{eid}/check-meds", {"medications": [{"name": "Sulfacetamide", "sig": "four times a day", "eye": "OD"}]})))
        _, body = draft(a, eid, "Lens OS clear. Assessment: dry eye. Plan: artificial tears.", [MILD])
        out += [sign(a, eid, body), at(eid)]
        _, two = new_visit(a, pid=pid)
        out += [at(two), press(0, "again", two), press(0, "open", two), press(0, "done", two, "technician"), press(0, "done", two), a("provider", "POST", f"/encounters/{two}/cancel", {"reason": "opened twice", "seen": ["measurements"]})[0]]
        _, three = new_visit(a, pid=pid)
        out += [at(three), press(1, "done", three), press(1, "take back", three), press(0, "done", None), press(2, "open", three), at(three)]
        return [out, chart(a, pid), rows((200, ok(a("provider", "GET", f"/patients/{pid}"))))]
    same(both, "next time", story)


def test_a_note_for_the_next_visit_said_again_and_dictated(both):
    """The same words at the next visit take the place of the old ones, the dictation keeps every word, and an allergy in one still warns after Done."""
    def story(a):
        seen = lambda r: [r[0], [{k: v for k, v in n.items() if k not in ("next_id", "written_at", "by", "ended_by_name")} for n in r[1]["next_time"]] if r[0] == 200 else None]      # noqa: E731
        keep = lambda eid, words: (i := str(uuid.uuid4()), a("provider", "POST", f"/encounters/{eid}/next-time", {"next_id": i, "words": words}))      # noqa: E731
        at = lambda eid: seen((200, ok(a("provider", "GET", f"/encounters/{eid}"))["context"]))      # noqa: E731
        pid, one = new_visit(a)
        out = [seen(keep(one, w)[1]) for w in ("do gonioscopy", "If the pressure is < 12, stop timolol", "If the pressure is > 12, stop timolol", "remember he is allergic to sulfa")]
        text = "Lens OS clear. Assessment: dry eye. Plan: artificial tears. Remind me next visit to do gonioscopy."
        out.append(seen(keep(one, "dilate him")[1]))
        made = ok(a("provider", "POST", f"/encounters/{one}/process", {"transcript": text}))
        out += [made.get("transcript"), made["findings"]]
        _, body = draft(a, one, text, [MILD])
        out += [sign(a, one, body), at(one)]
        _, two = new_visit(a, pid=pid)
        mine, r = keep(two, "Do gonioscopy.")
        out += [seen(r), seen(a("provider", "POST", f"/next-time/{mine}", {"do": "take back", "encounter_id": two}))]
        keep(two, "Do gonioscopy")
        sulfa = next(n["next_id"] for n in ok(a("provider", "GET", f"/encounters/{two}"))["context"]["next_time"] if "sulfa" in n["words"])
        out.append(seen(a("technician", "POST", f"/next-time/{sulfa}", {"do": "done", "encounter_id": two})))
        out.append(ok(a("provider", "POST", f"/encounters/{two}/check-meds", {"medications": [{"name": "Sulfacetamide", "sig": "four times a day", "eye": "OD"}]})))
        out += [at(one), at(two), at(new_visit(a, pid=pid)[1])]
        return [out, chart(a, pid)]
    same(both, "next time, said again", story)


def test_two_tabs_never_hide_the_newest_edits_or_a_new_warning(both):
    """The demo keeps the last answer about a working copy: one that was on its way while something changed must not be kept as the newest."""
    demo = both[1]
    pid, eid = new_visit(demo)
    path, chart_path = f"/encounters/{eid}/physician-draft", f"/patients/{pid}"
    _, body = draft(demo, eid, "Assessment: primary open angle glaucoma both eyes. Plan: start timolol 0.5% OU twice daily. Return in 3 months.", [MILD])
    save = lambda at, plan: ("provider", "PUT", path, {"expected_revision": at, "source_draft_version": 1, "review_decisions": [], "request_id": str(uuid.uuid4()),  # noqa: E731
                                                       "content": {k: body[k] for k in NOTE[1:]} | {"findings": {**body["findings"], "plan_text": plan}}})
    ok(demo(*save(0, "First.")))
    ok(demo("technician", "POST", chart_path + "/allergies", {"substance": "latex"}))       # the kept answer is out of date
    read, saved = demo.together(("provider", "GET", path, None), save(1, "Second, the important one."))
    assert ok(read) and ok(saved)["working"]["revision"] == 2
    assert ok(demo("provider", "GET", path))["working"]["content"]["findings"]["plan_text"] == "Second, the important one."
    ok(demo("technician", "POST", chart_path + "/allergies", {"substance": "iodine"}))
    demo.together(("provider", "GET", path, None), ("technician", "POST", chart_path + "/problems", {"description": "Asthma", "code": "J45.909"}))
    assert any("timolol" in i["item_id"] for i in ok(demo("provider", "GET", path))["review"]["items"])


def test_an_injection_an_amendment_and_a_corrected_claim(both):
    def story(a):
        pid, eid = new_visit(a)
        note, body = draft(a, eid, "Macula OD subretinal fluid. Eylea injection OD today, tolerated well. Assessment: wet AMD OD. Plan: return in 4 weeks.", [WET])
        body["billing"]["icd10_codes"] = [WET]
        done = sign(a, eid, body)                     # nobody said which drug: a task for the staff
        assert done[-1][0] == 200, done
        claim = done[-1][1]["claim"]
        done[-1][1]["claim_review"] = []              # the demo does not bill the drug (LEFT_OUT)
        amended = a("provider", "POST", f"/encounters/{eid}/amend", {"text": "Correction: it was the right eye, faricimab."})[1]
        lines = [{k: c[k] for k in ("code", "description", "modifiers")} for c in claim["cpt_codes"]]
        wrong = a("biller", "POST", f"/claims/{claim['claim_id']}/correct", {"cpt_codes": [{"code": "6702", "description": "x", "modifiers": []}], "icd10_codes": [WET], "reason": "wrong code"})
        assert wrong[0] != 200, (type(a), wrong)
        right = ok(a("biller", "POST", f"/claims/{claim['claim_id']}/correct", {"cpt_codes": [{**lines[0], "code": "92012", "description": "Eye exam, intermediate"}, *lines[1:]], "icd10_codes": [WET], "reason": "intermediate exam"}))
        return note, done, amended["content"], wrong[0], float(right["total_charges"]), [c["code"] for c in right["cpt_codes"]], [t for t in chart(a, pid)["tasks"] if '"clinical"' in t], next_visit(a, pid)
    same(both, "injection", story)


def test_prices_and_code_search(both):
    real, demo = ([{x["code"]: float(x["price"]) for x in ok(a("admin", "GET", "/clinic/prices")) if x.get("price") is not None} for a in both])
    assert demo and {k: real.get(k) for k in demo} == demo
    for q, assessment in (("", "Primary open angle glaucoma, mild, both eyes."), ("H40.11", ""), ("dry eye right", "")):
        same(both, q or assessment, lambda a: a("provider", "POST", "/diagnosis-codes", {"q": q, "assessment": assessment}))
    same(both, "billing codes", lambda a: a("provider", "GET", "/billing-codes"))


def test_dictated_words_that_are_in_no_note_yet(both):
    """Kept while they are spoken, never overwritten by an older window, gone with the note, never signed or cancelled over in silence (app/spoken_words.py)."""
    def story(a):
        first, more = "Cornea clear both eyes. Assessment: glaucoma suspect OU. Plan: return in 6 months.", " Start timolol 0.5% OU twice daily."
        _, eid = new_visit(a)
        put = lambda words, rev=0, version=0: a("provider", "PUT", f"/encounters/{eid}/spoken-words", {"words": words, "expected_revision": rev, "draft_version": version})  # noqa: E731
        get = lambda: a("provider", "GET", f"/encounters/{eid}/spoken-words")  # noqa: E731
        out = [get(), put("Cornea clear"), put(first, 1), put("Another window", 1), get()]
        _, body = draft(a, eid, first, [MILD])
        out += [get(), put(first, 2), put(first + more, get()[1]["revision"], 1), sign(a, eid, body), a("provider", "POST", f"/encounters/{eid}/cancel", {"reason": "Duplicate visit"})]
        assert out[8][-1][1]["detail"]["code"] == "words_elsewhere" and "dictated words" in out[9][1]["detail"]["has"], out[8:]
        out += [put("", get()[1]["revision"], 1), get(), sign(a, eid, body)[-1], put("late", 9, 1), get()]
        assert [x[0] for x in out[:8] + out[9:]] == [200, 200, 200, 409, 200, 200, 409, 200, 409, 200, 200, 200, 409, 409], out[9:]
        return out
    same(both, "spoken words", story)


def test_words_dictated_into_the_wrong_chart(both):
    """The question, the list and the move (app/wrong_chart.py): the words are in one chart only, a note made of them is not shown any more, and what is saved afterwards goes on counting."""
    def story(a):
        said, own = "This is Mrs. Quimberly, a 45 year old woman. Cornea OD inferior thinning. Assessment: keratoconus right eye.", "Lens clear both eyes. Assessment: dry eye both eyes. Plan: warm compresses."
        pid, eid = new_visit(a)
        _, other = new_visit(a, pid=ok(a("frontdesk", "POST", "/patients?confirm_new=true", {"first_name": "Lucia", "last_name": "Quimberly", "dob": "1981-05-05"}))["patient_id"])
        post = lambda what, body, at=eid: a("provider", "POST", f"/encounters/{at}/{what}", body)  # noqa: E731
        kept = lambda at: a("provider", "GET", f"/encounters/{at}/spoken-words")[1]  # noqa: E731
        put = lambda words, at=eid, version=0: a("provider", "PUT", f"/encounters/{at}/spoken-words", {"words": words, "expected_revision": kept(at)["revision"], "draft_version": version})  # noqa: E731
        lists = lambda named="": [x[1] | {"visits": [v for v in x[1]["visits"] if v["encounter_id"] == other]} for x in [post("move-words", {"text": said, "named": named})]]  # noqa: E731
        out = [post("whose", {"text": own}), post("whose", {"text": said}), post("process", {"transcript": said, "chart_ok": []}), lists(), lists("Zebulon Xanthopoulos")]
        ids = [m["id"] for m in out[1][1]["marks"]]
        assert len(ids) == 2 and out[2][0] == 409 and out[3][0]["visits"][0]["named"], out[:4]
        _, body = draft(a, eid, own + "\n" + said, [])
        out += [a("provider", "PUT", f"/encounters/{eid}/physician-draft", {"expected_revision": 0, "source_draft_version": 1, "review_decisions": [], "request_id": str(uuid.uuid4()), "content": {k: body[k] for k in NOTE[1:]}})[0]]
        a("provider", "POST", f"/patients/{pid}/allergies", {"substance": "Sulfa"})
        out += [lists(), put(own + "\n" + said, version=0), put("Vision good.", other)]
        out += [post("move", {"text": own + "\n" + said, "start": 0, "to": eid, "expected_revision": 0}), post("move", {"text": "Something else.", "start": 0, "to": other, "expected_revision": 99})]
        out += [post("move", {"text": own + "\n" + said, "start": len(own) + 1, "to": other, "expected_revision": kept(eid)["revision"]}), kept(eid), kept(other)]
        out += [a("provider", "GET", f"/encounters/{eid}/physician-draft"), a("provider", "GET", f"/encounters/{eid}")[1]["notes"]]
        assert out[-4]["words"] == own and out[-3]["words"].endswith(said) and out[-1] == [], out[-5:]
        out += [post("whose", {"text": out[-3]["words"]}, other), put("Wrong patient. Lens clear.")]
        out += [post("move", {"text": "Wrong patient. Lens clear.", "start": 0, "to": other, "expected_revision": kept(eid)["revision"]}), kept(eid), kept(other), post("whose", {"text": "Wrong patient. Lens clear."}, other), post("whose", {"text": "Wrong patient. Lens clear."})]
        # another window still shows what was moved away: not kept here again, no note of it, until the physician says that it belongs here
        out += [put(said), put(own + " " + said), post("whose", {"text": said}), post("process", {"transcript": said, "chart_ok": None}), put("Vision good both eyes.")]
        assert [x[0] for x in out[-5:]] == [409, 409, 200, 409, 200] and out[-3][1]["marks"][0]["kind"] == "moved", out[-5:]
        out += [post("move", {"text": "Vision good both eyes. " + said, "start": 0, "to": other, "expected_revision": kept(eid)["revision"], "draft_version": 1}), post("move", {"text": "Vision good both eyes.\n" + said, "start": 23, "to": other, "expected_revision": kept(eid)["revision"], "draft_version": 0}), kept(eid), kept(other)]
        # what was done on this chart meanwhile is named
        reminder = {"kind": "reminder", "item": uuid.uuid4().hex[:16], "text": "check the angle"}
        out += [a("provider", "PUT", f"/encounters/{eid}/assistant-kept", reminder)[0], a("provider", "POST", f"/patients/{pid}/asked", {"list": "medications", "shown": []})[0]]
        entered = post("move-words", {"text": said})[1]
        out += [sorted((x["kind"], x["text"]) for x in entered["entered"]), entered["pressed"]]
        assert ("reminder", "check the angle") in out[-2] and ("asked", "medications gone through with the patient") in out[-2], out[-2]
        a("provider", "PUT", f"/encounters/{eid}/assistant-kept", {"kind": "reminder", "item": reminder["item"], "done": True})
        put("")
        _, body = draft(a, eid, own, [MILD])      # numbers go on: nothing that went means anything again
        save = {"source_draft_version": 2, "review_decisions": [], "request_id": str(uuid.uuid4()), "content": {k: body[k] for k in NOTE[1:]}}
        out += [a("provider", "PUT", f"/encounters/{eid}/physician-draft", {"expected_revision": 0, **save}), a("provider", "PUT", f"/encounters/{eid}/physician-draft", {"expected_revision": 0, **save}), sign(a, eid, body | {"working_revision": 2})[-1]]
        assert [x[0] for x in out[-3:]] == [200, 200, 200], out[-3:]
        out += [post("move", {"text": said, "start": 0, "to": eid, "expected_revision": 0}, other)]
        return out
    same(both, "the wrong chart", story)
