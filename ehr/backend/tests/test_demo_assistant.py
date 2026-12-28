"""The visit assistant in the public demo says what the server says (app/listen.py, app/recap.py). It asks the database about everything that ever stood on a chart, and web/demo_engine/bridge.py answers
those questions in Python (Db._chart). So charts with a past, the demo's own and random ones, are put into both, and the answers must be the same, word for word."""
import datetime as dt
import json
import os
import random
import uuid

import psycopg
import pytest
from psycopg.types.json import Jsonb

from tests.test_demo_engine import MILD, STORIES, WET, both, differences, draft, listed, new_visit, ok, plain, sign  # noqa: F401
from tests.test_integrity import h  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401

T = dt.date.today()
SAYS = ["", "Glaucoma follow-up. No known allergies. Last pressure was 22 right eye. Cornea clear both eyes. Lens OS 2+ nuclear sclerosis. Assessment: mild open angle glaucoma both eyes. Plan: start timolol 0.5% both eyes twice daily.",
        "NKDA. Last pressure was 16 left eye. Lens OD 3+ cortical cataract. Never had an injection. Last injection was 4 weeks ago. Plan: amoxicillin 500 mg twice a day for a week. Start brimonidine left eye three times a day.",
        "New floaters right eye. Assessment: wet AMD left eye, dry AMD right eye. Eylea injection left eye today. Plan: return in 4 weeks."]

ASKS = ["why was timolol stopped?", "is she on a steroid", "last visual field", "how many injections left eye", "glaucoma", "pressure on timolol", "when is her next appointment", "did she miss an appointment", "what happened last year", "side effects", "does she smoke", "visual feild in the right eye", "what is she taking for glaucoma", "right pressure last 3 visits", "how many injections in the last year", "is she booked in January", "is she on timolol for her glaucoma", "what was the pressure before the last injection", "vision since the first injection", "was the pressure ever above 20", "can she take Diamox?", "is timolol ok for her left eye?", "can she have Iluvien?", "which pressure drops are left?", "how far apart were the injections", "highest pressure since the laser", "catch me up", "what is still open?", "how old is she?", "who saw her last?", "is she insured?", "does she need an interpreter?", "what changed since the last visit?", "what happened since the last injection", "what changed since I last saw her", "what happened last year?", "summarize the last three visits", "everything about the left eye", "when is she due for a visual field?", "did she call?", "did we order anything last time?", "what drops has she failed?", "can I dilate her?", "when was her last dilated exam?", "has she ever had an OCT?", "what is her glasses prescription?", "what is her phone number?", "how long since the surgery?", "what did she complain about last time?", "when was the last refill?", "what did we bill last time?", "did the letter go out?", "did we do what I planned?", "is she phakic?", "did the cup change?", "does she miss appointments?"]

ASK_ALL = ["problem=glaucoma", "problem=glaucoma&target=true", "problem=diabetes&untested=dilated&when=1 year", "untested=field&when=this year", "drug=latanoprost", "drug=beta blocker&unbooked=true", "drug=eylea", "allergy=sulfa", "above=20", "above=20&when=1 year", "given=injection&when=1 year",
           "given=injection&when=this year&count=true", "given=laser&when=3 years", "seen=true&when=last month&count=true", "seen=true&when=this year", "away=true&when=8 weeks", "away=true&unbooked=true", "unbooked=true", "referrals=true", "planned=cataract", "planned=surgery"]


class Charts:
    """Rows as the demo keeps them, put into the demo's store and into Postgres."""
    def __init__(self, env, both):  # noqa: F811
        self.env, (self.real, self.demo) = env, both
        with psycopg.connect(env["owner"]) as conn:
            self.clinic, self.doctor = conn.execute("SELECT clinic_id, user_id FROM users WHERE email = 'provider@demo.example'").fetchone()
            self.columns = {t: {c for c, in conn.execute("SELECT column_name FROM information_schema.columns WHERE table_name = %s", (t,))} for t in ("patients", "encounters", "clinical_findings", "notes", "medications", "problems", "allergies", "treatments", "tasks", "recalls", "appointments", "billing_claims", "eligibility_checks")}

    def put(self, conn, table, row, **more):
        row = {**row, **more, "clinic_id": self.clinic}
        for k in ("provider_id", "created_by", "recorded_by", "cancelled_by", "ended_by", "removed_by", "stopped_by", "done_by"):
            if row.get(k) or k in self.columns[table] and k in ("provider_id", "created_by", "recorded_by"):
                row[k] = self.doctor
        row = {k: Jsonb(v) if isinstance(v, dict | list) else v for k, v in row.items() if k in self.columns[table]}
        conn.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join(['%s'] * len(row))})", list(row.values()))

    def load(self, db):
        """The whole store of the demo goes into Postgres, with the same ids (the demo's own patients p0, p1 ... get one each)."""
        text = json.dumps(db)
        for p in db["patients"]:
            if len(p["patient_id"]) < 36:
                text = text.replace(f'"{p["patient_id"]}"', f'"{uuid.uuid4()}"')
        db = json.loads(text)
        for p in db["patients"]:      # the server's own demo clinic has an Ada Synthetic as well: a second chart of one person says less
            p["last_name"] = "Q" + "".join(chr(97 + int(c, 16)) for c in uuid.uuid4().hex[:12])
        ok(self.demo("store", "PUT", "", db))
        self.ids = {p["patient_id"] for p in db["patients"]}
        with psycopg.connect(self.env["owner"]) as conn:
            conn.execute("SET session_replication_role = replica")
            for p in db["patients"]:
                self.put(conn, "patients", p)
            for e in db["encounters"]:
                self.put(conn, "encounters", e)
                if db["findings"].get(e["encounter_id"]):
                    self.put(conn, "clinical_findings", db["findings"][e["encounter_id"]], encounter_id=e["encounter_id"])
            of = {e["encounter_id"]: e["patient_id"] for e in db["encounters"]}
            for n in db["notes"]:
                self.put(conn, "notes", n)
            for c in db["claims"]:
                self.put(conn, "billing_claims", c, patient_id=of[c["encounter_id"]])
            for c in db["eligibility"]:
                self.put(conn, "eligibility_checks", c)
            for t in ("medications", "problems", "allergies", "treatments", "tasks", "recalls", "appointments"):
                for r in db[t]:
                    self.put(conn, t, r)
            for a in db.get("allergies_off", ()):
                self.put(conn, "allergies", a)
        return db

    def same(self, name, method, path, body=None):
        real, demo = (a("provider", method, path, body) for a in (self.real, self.demo))
        assert real[0] == 200, real
        found = differences(*(plain(json.loads(json.dumps(x).replace("Dr. Demo Provider", "Demo Provider"))) for x in (real, demo)))      # the made-up doctor has a title in the demo
        assert not found, "\n".join([name, path, *found])
        return real[1]


    def same_people(self, name, q):
        """A question about all patients: each side has others as well, so the patients both have are compared, and how it was counted."""
        real, demo = (ok(a("provider", "GET", f"/ask-all?{q}")) for a in (self.real, self.demo))
        real, demo = ({"how": x["how"], "rows": [r for r in x["rows"] if r["patient_id"] in self.ids]} for x in (real, demo))
        found = differences(*(plain(json.loads(json.dumps(x).replace("Dr. Demo Provider", "Demo Provider"))) for x in (real, demo)))
        assert not found, "\n".join([name, q, *found])
        return real["rows"]


@pytest.fixture(scope="module")
def charts(env, both):  # noqa: F811
    return Charts(env, both)


def notes_of(a, eid, say):
    n = ok(a("provider", "POST", f"/encounters/{eid}/process", {"transcript": say}))
    return {"transcript": say, **{k: n[k] for k in ("findings", "billing", "orders", "medications", "follow_up")}}


def test_the_demos_own_patients(charts):
    ok(charts.demo("provider", "GET", "/encounters"))      # the first visit fills it
    db = charts.load(ok(charts.demo("store", "GET", "")))
    told = {}
    for e in db["encounters"]:
        if e["status"] not in ("queued", "in-progress"):
            continue
        who, at = next(p["first_name"] for p in db["patients"] if p["patient_id"] == e["patient_id"]), f"/encounters/{e['encounter_id']}"
        lines = charts.same(who, "GET", f"{at}/recap")["lines"]
        facts = [charts.same(f"{who}: {say[:30]}", "POST", f"{at}/listen", {"transcript": say})["facts"] for say in SAYS]
        body = notes_of(charts.real, e["encounter_id"], SAYS[1])
        assert plain(body) == plain(notes_of(charts.demo, e["encounter_id"], SAYS[1])), who
        facts.append(charts.same(f"{who}: with a note", "POST", f"{at}/listen", body)["facts"])
        charts.same(f"{who}: recap with a note", "GET", f"{at}/recap")
        over = charts.same(f"{who}: over time", "GET", f"{at}/over-time")
        if who == "Nora":
            assert len(over["OD"]["visits"]) > 1 and {d["name"].split()[0] for d in over["OD"]["drops"]} == {"timolol", "latanoprost", "prednisolone"}, over
        found = {q: charts.same(f"{who}: {q}", "POST", f"{at}/look-up", {"question": q}) for q in ASKS}
        # the same questions on the patient's chart, where no visit is open
        chart = f"/patients/{e['patient_id']}"
        for q in ASKS:
            charts.same(f"{who}, chart: {q}", "POST", f"{chart}/look-up", {"question": q})
        assert charts.same(f"{who}, chart: over time", "GET", f"{chart}/over-time") == over
        if who == "Nora":
            assert "burning" in found[ASKS[0]]["chart"][0]["text"] and found[ASKS[1]]["chart"][0]["text"].startswith("prednisolone") and found[ASKS[7]]["chart"][0]["title"].startswith("Missed"), found
            story = found["catch me up"]["story"]
            assert any("timolol" in e["text"] and "burning" in e["text"] for e in story["eyes"][0]["events"]) and any("missed" in x for x in story["visits"]) and story["eyes"][0]["measured"], story
        told[who] = [x["text"] for x in lines], [[f["about"] for f in x] for x in facts]
    # a question about all patients: the whole clinic of the demo, row by row
    named = {q: len(charts.same_people("all", q)) for q in ASK_ALL}
    assert named["problem=glaucoma"] > 1 and named["drug=latanoprost"] > 1 and named["seen=true&when=this year"] + named["away=true&when=8 weeks"] > 1, named
    lines, facts = told["Nora"]      # the patient made for it: what a visitor is told to try has to work
    assert lines[0].startswith("Pressure 28, was 16 on ") and "prednisolone acetate 1% (steroid) added to the list" in lines[0] and lines[1].startswith("Appointment missed")
    assert any("hydroxychloroquine 200 mg on the medication list at least since" in x and "no OCT of the macula or visual field" in x for x in lines), lines
    assert facts[1] == ["Left eye, lens", "Allergies", "Right eye, last pressure", "Stopped before"], facts[1]
    assert told["Ada"][0][0].startswith("Glaucoma on the problem list") and told["Omar"][0] == []


# ---------- what the visits of the demo itself leave behind ----------

def earlier(charts, a, pid, days=40):
    """Everything on this chart happened so many days before."""
    if a is charts.demo:
        db = ok(a("store", "GET", ""))
        mine = {e["encounter_id"] for e in db["encounters"] if e["patient_id"] == pid}

        def back(x):
            if isinstance(x, str) and len(x) >= 10 and x[4:5] == x[7:8] == "-" and x[:4].isdigit():
                return (dt.date.fromisoformat(x[:10]) - dt.timedelta(days=days)).isoformat() + x[10:]
            return x
        for rows in db.values():
            for r in rows if isinstance(rows, list) else ():
                if r.get("patient_id") == pid or r.get("encounter_id") in mine:
                    r.update({k: back(v) for k, v in r.items() if k != "dob"})
        ok(a("store", "PUT", "", db))
        return
    with psycopg.connect(charts.env["owner"]) as conn:
        conn.execute("SET session_replication_role = replica")
        for t in charts.columns:
            when = [c for c, in conn.execute("SELECT column_name FROM information_schema.columns WHERE table_name = %s AND data_type IN ('date', 'timestamp with time zone') AND column_name <> 'dob'", (t,))]
            whose = "patient_id = %(p)s" if "patient_id" in charts.columns[t] else "encounter_id IN (SELECT encounter_id FROM encounters WHERE patient_id = %(p)s)"
            if when:
                conn.execute(f"UPDATE {t} SET {', '.join(f'{c} = {c} - make_interval(days => {days})' for c in when)} WHERE {whose}", {"p": pid})


INJECTED = {"injected": ("Macula OS subretinal fluid. Eylea injection left eye today, tolerated well. Assessment: wet AMD left eye. Plan: return in 4 weeks.", {}, True, {**WET, "code": "H35.3221", "eye": "OS"})}


@pytest.mark.parametrize("name", [*STORIES, *INJECTED])
def test_the_visit_after_a_signed_one(charts, name):
    say, before, stop, dx = {**STORIES, **INJECTED}[name]
    told = []
    for a in (charts.real, charts.demo):
        pid, eid = new_visit(a, before)
        _, body = draft(a, eid, say.replace("Plan:", "Assessment: primary open angle glaucoma both eyes. Plan:") if name in STORIES else say, [dx])
        body["billing"]["icd10_codes"] = [dx]
        status, asked = listed(a, eid, body)
        if status == 200:
            body["medication_list"] = {"shown": asked["shown"], "answers": [{"med_id": q["med_id"], "stop": True} for q in asked["questions"]] if stop else []}
        if name in INJECTED:
            body["treatments"] = [{"code": "67028", "eye": "OS", "drug": "aflibercept 2 mg (Eylea)"}]
        assert sign(a, eid, body)[-1][0] == 200
        earlier(charts, a, pid)
        ok(a("technician", "POST", f"/patients/{pid}/medications", {"name": "Pred Forte", "eye": "OU", "sig": "four times daily"}))
        ok(a("technician", "POST", f"/patients/{pid}/allergies", {"substance": "latex"}))
        _, eid = new_visit(a, pid=pid, base={"iop_od": 27, "iop_os": 29, "va_sc_od": "20/40", "va_sc_os": "20/20"})
        at = f"/encounters/{eid}"
        heard = [ok(a("provider", "POST", f"{at}/listen", {"transcript": s}))["facts"] for s in (*SAYS, "Plan: start timolol 0.5% both eyes. Start latanoprost. Eylea injection right eye today.")]
        note = notes_of(a, eid, SAYS[3])
        facts = [ok(a("provider", "GET", f"{at}/recap")), heard, ok(a("provider", "POST", f"{at}/listen", note))["facts"]]
        for f in [f for part in (*heard, facts[2]) for f in part]:
            del f["id"]      # made from the ids of the rows, which are not the same here
        told.append(facts)
    real, demo = (plain(json.loads(json.dumps(x))) for x in told)
    assert not (found := differences(real, demo)), "\n".join([name, *found])
    assert len(told[0][0]["lines"]) >= 3 and any(told[0][1]), told[0]


# ---------- random charts ----------

DRUGS = ["timolol 0.5%", "latanoprost 0.005%", "prednisolone acetate 1%", "Cosopt", "hydroxychloroquine 200 mg", "tamoxifen", "metformin 500 mg", "Pred Forte", "brimonidine 0.2%", "elmiron 100 mg", "artificial tears"]
PROBLEMS = [("H40.1131", "Open-angle glaucoma, mild"), ("Z96.1", "Artificial lens"), ("E11.9", "Type 2 diabetes"), ("H35.3211", "Wet AMD, active"), (None, "glaucoma"), ("N18.4", "Chronic kidney disease"), ("H25.13", "Nuclear cataract")]
WORDS = ["", "", "OCT macula stable", "visual field full", "dilated exam, no retinopathy", "Humphrey next visit", "continue drops", "return in 6 months", "timolol burns", "had her Plaquenil screening elsewhere"]


def random_chart(r: random.Random) -> dict:
    uid, eye = (lambda: str(uuid.UUID(int=r.getrandbits(128), version=4))), (lambda: r.choice(["OD", "OS", "OU", "NA"]))
    ticks = iter(range(10 ** 6))
    at = lambda days: (dt.datetime.combine(T, dt.time(0), dt.UTC) - dt.timedelta(days=days) + dt.timedelta(milliseconds=next(ticks))).isoformat(timespec="milliseconds").replace("+00:00", "Z")      # noqa: E731 (from midnight on: a row of today must never lie in the future)
    ago = lambda far=900: r.choice([0, 1, 7, 29, 30, 100, r.randint(0, far), r.randint(0, far), 2000, 2300])      # noqa: E731
    pid, db = uid(), {k: [] for k in ("patients", "encounters", "notes", "claims", "medications", "problems", "allergies", "treatments", "tasks", "recalls", "appointments", "eligibility")}
    db.update(findings={}, meta={"days": [T.isoformat()]})
    db["patients"].append({"patient_id": pid, "first_name": "Rand", "last_name": "Chart" + pid[:8], "dob": "1950-01-01", "sex": "F", "created_at": at(3000)})
    # p10 exists already: the demo does not add its own clinic day to this store
    db["patients"].append({"patient_id": "p10", "first_name": "Nobody", "last_name": "Here" + uid()[:8], "dob": "1950-01-01", "sex": "F", "created_at": at(3000)})
    seen, ended = [], lambda: {"ended_at": at(1), "ended_by": "u-provider", "ended_reason": "over"}

    def boxes():
        f = {}
        for k in ("va_sc", "va_cc", "iop", "lens", "macula", "periphery", "vitreous", "visual_fields"):
            for s in ("od", "os"):
                if r.random() < .5:
                    f[f"{k}_{s}"] = {"iop": r.randint(8, 34), "lens": r.choice(["artificial lens, clear", "2+ nuclear sclerosis", "clear"]), "macula": r.choice(["drusen", "no view", "flat"]), "periphery": "flat", "vitreous": "clear", "visual_fields": r.choice(["full to confrontation", "superior arcuate 24-2"])}.get(k, r.choice(["20/20", "20/50", "HM"]))
        return {**f, "assessment_text": r.choice(["", "Glaucoma both eyes. " + r.choice(WORDS), "wet AMD OD"]), "plan_text": r.choice(WORDS)}

    days = sorted({r.choice([0, r.randint(1, 60), r.randint(1, 900), r.randint(300, 2500)]) for _ in range(r.randint(0, 5))}, reverse=True)
    for d in [*days, 0]:
        e = {"encounter_id": uid(), "patient_id": pid, "provider_id": "u-provider", "date_of_service": (T - dt.timedelta(days=d)).isoformat(), "chief_complaint": r.choice(["follow-up", "red eye", "new floaters right eye", "plaquenil check", "OCT", None]), "created_at": at(d)}
        last = len(seen) == len(days)
        e["status"] = r.choice(["queued", "in-progress"]) if last else r.choice(["signed", "billed", "billed", "billed", "cancelled", "in-progress"])
        seen.append(e)
        if e["status"] == "cancelled":
            e.update(cancelled_at=at(d), cancel_reason="opened by mistake", cancelled_by="u-provider")
        db["encounters"].append(e)
        if r.random() < .85:
            db["findings"][e["encounter_id"]] = boxes()
        if e["status"] in ("signed", "billed"):
            e["signed_at"] = at(max(d - r.choice([0, 0, 0, 1]), 0))
            codes = [{"code": c, "description": "x", "eye": "OU"} for c in r.sample(["92083", "92134", "92133", "92250", "67028"], r.choice([0, 0, 1, 2]))]
            f = db["findings"].get(e["encounter_id"], {})
            dx = [{"code": c, "description": t, "eye": eye()} for c, t in r.sample(PROBLEMS, 2) if c]
            db["notes"].append({"note_id": uid(), "encounter_id": e["encounter_id"], "version": 1, "kind": "signed", "content": {"findings": f, "billing": {"procedures": [], "diagnostics": codes, "icd10_codes": dx}, "follow_up": r.choice(WORDS)}, "transcript": r.choice([None, *WORDS]), "created_at": e["signed_at"]})
            if r.random() < .3:
                db["notes"].append({"note_id": uid(), "encounter_id": e["encounter_id"], "version": 2, "kind": "amendment", "content": r.choice([{"text": "The right pressure was 18."}, {"text": "visual field was done", "billing_codes": ["92014", "92083"]}, {"text": "new glasses", "glasses": True}]), "transcript": None, "created_at": at(r.randint(0, d))})
            if codes and r.random() < .6:
                for gone in r.choice([[None], [at(0), None]]):
                    db["claims"].append({"claim_id": uid(), "encounter_id": e["encounter_id"], "total_charges": "10.00", "cpt_codes": codes if gone else codes[1:], "icd10_codes": dx, "clearinghouse_status": "paid", "superseded_at": gone, "created_at": at(d)})
        elif e["status"] == "in-progress" and not last and r.random() < .5:
            db["notes"].append({"note_id": uid(), "encounter_id": e["encounter_id"], "version": 1, "kind": "ai_draft", "content": {}, "transcript": r.choice(WORDS), "created_at": at(d)})
    now, old = seen[-1], [e["encounter_id"] for e in seen[:-1]]
    for name in r.sample(DRUGS, r.randint(0, 6)):
        on = ago()
        m = {"med_id": uid(), "patient_id": pid, "name": name, "eye": eye(), "sig": "daily", "status": r.choice(["active", "active", "stopped"]), "erx_status": "n/a", "source": r.choice(["technician", "signed visit"]), "recorded_at": at(on), "encounter_id": r.choice([None, *old])}
        if m["status"] == "stopped":
            m.update(stopped_at=at(r.randint(0, on)), stopped_reason=r.choice(["burning", "no longer needed", "allergic reaction", None, "ineffective"]), stopped_encounter=r.choice([None, now["encounter_id"], *old]), mistake=r.random() < .2)
            if r.random() < .3:
                new = {**m, "med_id": uid(), "status": "active", "stopped_at": None, "stopped_reason": None, "stopped_encounter": None, "mistake": False, "sig": "twice daily", "recorded_at": m["stopped_at"]}
                m["replaced_by"] = new["med_id"]
                db["medications"].append(new)
        db["medications"].append(m)
    for code, text in r.sample(PROBLEMS, r.randint(0, 4)):
        p = {"problem_id": uid(), "patient_id": pid, "code": code, "description": text, "eye": eye(), "status": r.choice(["active", "active", "resolved", "mistake"]), "source": "technician", "recorded_at": at(ago()), "encounter_id": r.choice([None, *old])}
        if p["status"] == "active" and r.random() < .3:
            db["problems"].append({**p, "problem_id": uid(), "status": "replaced", "replaced_by": p["problem_id"], "recorded_at": at(2100), **ended()})
        elif p["status"] != "active":
            p.update(ended())
        db["problems"].append(p)
    for s in r.sample(["penicillin", "sulfa", "latex", "timolol"], r.choice([0, 1, 2])):
        db["allergies"].append({"allergy_id": uid(), "patient_id": pid, "substance": s, "reaction": "rash", "severity": "mild", "source": "technician", "recorded_at": at(ago())})
    if r.random() < .3:
        db["allergies_off"] = [{"allergy_id": uid(), "patient_id": pid, "substance": "codeine", "reaction": None, "severity": None, "source": "technician", "recorded_at": at(900), "removed_at": at(ago(800)), "removed_reason": "It was nausea", "removed_by": "u-provider"}]
    for on in [ago(400) for _ in range(r.randint(0, 5))]:
        of = r.choice([None, now["encounter_id"], *old])
        db["treatments"].append({"treatment_id": uid(), "patient_id": pid, "encounter_id": of, "code": "67028" if of else None, "name": "Intravitreal injection", "eye": r.choice(["OD", "OS", "NA"]), "drug": r.choice([None, "aflibercept 2 mg (Eylea)", "triamcinolone (Triesence)", "fluocinolone (Iluvien)"]), "lot": None,
                                 "done_on": (T - dt.timedelta(days=on)).isoformat(), "note": r.choice([None, "OCT done there"]), "source": "signed visit" if of else "technician", "recorded_at": at(r.randint(0, on)), **r.choice([{"removed_at": None}, {"removed_at": None}, {"removed_at": at(0), "removed_by": "u-provider", "removed_reason": "wrong eye"}])})
    for _ in range(r.randint(0, 3)):
        done = r.choice([None, at(ago())])
        db["tasks"].append({"task_id": uid(), "patient_id": pid, "encounter_id": r.choice([None, *old]), "kind": "order", "title": r.choice(["Visual field, both eyes", "OCT macula", "Call patient"]), "detail": r.choice([None, "fields"]), "status": "done" if done else "open", "resolution": "done, normal" if done else None, "done_at": done, "created_at": at(ago()), "role": "technician"})
    for _ in range(r.choice([0, 0, 1, 2])):
        rid = uid()
        db["recalls"].append({"recall_id": rid, "patient_id": pid, "due_on": (T + dt.timedelta(days=r.randint(-30, 90))).isoformat(), "reason": "glaucoma", "created_at": at(100), **r.choice([{"status": "due"}, {"status": "scheduled"}, {"status": "closed", "closed_reason": "moved away", "done_at": at(2), "done_by": "u-provider"}])})
        if r.random() < .5:
            db["appointments"].append({"appointment_id": uid(), "patient_id": pid, "provider_id": "u-provider", "starts_at": at(0), "reason": "follow-up", "status": "checked-in", "encounter_id": now["encounter_id"], "recall_id": rid})
    for _ in range(r.randint(0, 3)):
        db["appointments"].append({"appointment_id": uid(), "patient_id": pid, "provider_id": "u-provider", "starts_at": at(r.choice([-20, 0, 3, 50, 200])), "reason": r.choice([None, "visual field", "check"]), "status": r.choice(["scheduled", "no-show", "left", "cancelled"]), "encounter_id": None})
    return db


# in parts of ten: one test with all of them ran past the two minutes after which a stuck test is reported (run_tests.sh)
CHARTS, PART = int(os.environ.get("CHARTS", 60)), 10
KINDS, RAN = set(), set()


@pytest.mark.parametrize("first", range(0, CHARTS, PART))
def test_random_charts(charts, first):
    kinds = KINDS
    for n in range(first, min(first + PART, CHARTS)):
        db = random_chart(random.Random(n + int(os.environ.get("SEED", 0))))
        charts.load(db)
        e, name = db["encounters"][-1]["encounter_id"], f"chart {n + int(os.environ.get('SEED', 0))}"
        kinds |= {x["kind"] for x in charts.same(name, "GET", f"/encounters/{e}/recap")["lines"]}
        for say in SAYS:
            kinds |= {f["about"].split(",")[-1] for f in charts.same(f"{name}: {say[:30]}", "POST", f"/encounters/{e}/listen", {"transcript": say})["facts"]}
        charts.same(f"{name}: over time", "GET", f"/encounters/{e}/over-time")
        for q in ASK_ALL:
            charts.same_people(name, q)
        for q in ASKS:
            charts.same(f"{name}: {q}", "POST", f"/encounters/{e}/look-up", {"question": q})
        # once there is a note, it is what counts (both have one, the same)
        body, _ = (notes_of(a, e, SAYS[1 + n % 3]) for a in (charts.real, charts.demo))
        kinds |= {f"note: {f.get('kind') or f['about']}" for f in charts.same(f"{name}: with a note", "POST", f"/encounters/{e}/listen", body)["facts"]}
    RAN.add(first)


def test_the_random_charts_held_every_kind_of_line():
    if len(RAN) < len(range(0, CHARTS, PART)):
        pytest.skip("only after all parts of test_random_charts")
    kinds = KINDS
    assert {"watch", "added", "pressure", "missed", "Allergies", "Drug check", " lens", " last pressure", "Last injection", "note: leaving"} <= kinds, kinds


def test_a_newer_signed_visit_is_known(charts):
    """A visit left open while a newer one was signed: every "last ..." would be the one before the last, so the assistant only says that a newer one exists."""
    got = []
    for n in range(8):
        db = random_chart(random.Random(7000 + n))
        now = db["encounters"][-1]
        now["date_of_service"] = (T - dt.timedelta(days=r)).isoformat() if (r := [0, 1, 3, 40, 200, 500, 900, 2500][n]) else now["date_of_service"]
        charts.load(db)
        real, demo = (ok(a("provider", "GET", f"/encounters/{now['encounter_id']}"))["context"]["newer_visit"] for a in (charts.real, charts.demo))
        assert real == demo, (n, real, demo)
        got.append(bool(real))
    assert True in got and not got[0], got
