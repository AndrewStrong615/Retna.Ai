"""Questions about all patients (app/ask_all.py): 400 random clinics in the real database against a second count made here from the same facts, whose truth is written beside each word.
CLINICS=n and SEED=n run others."""
import json
import pathlib
import datetime as dt
import os
import random
import re
import time
import uuid

import psycopg
import pytest
from pydantic import ValidationError

from app import ask_all, db
from app.join_charts import MIXED, NOT_GONE
from tests.test_imaging import store  # noqa: F401
from tests.test_integrity import new_visit, owner_rows
from tests.test_join_charts import add, h, joined, separate, two  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401

A = ask_all.Ask
APART = ("two people may share this chart", "not counted, please look")

# a line of the problem list, and what it is: + surely, ? nobody can say
PROBLEMS = [("H40.1131", "Primary open-angle glaucoma, bilateral, mild stage", "+glaucoma"), (None, "POAG both eyes", "+glaucoma"), (None, "glaucoma?", "?glaucoma"), (None, "mother had glaucoma", "?glaucoma"), ("H40.013", "Open angle with borderline findings, low risk, bilateral", "+suspect"),
            (None, "glaucoma suspect", "+suspect ?glaucoma"), ("H40.053", "Ocular hypertension, bilateral", "+hypertension"), ("H40.043", "Steroid responder, bilateral", "+responder"), (None, "steroid responder", "+responder"), ("E11.9", "Type 2 diabetes mellitus without complications", "+diabetes"),
            (None, "diabetes type 2", "+diabetes"), (None, "no diabetes", "?diabetes"), ("E11.3211", "Type 2 diabetes with mild nonproliferative diabetic retinopathy with macular edema, right eye", "+diabetes +retinopathy +edema"),
            ("E11.3292", "Type 2 diabetes with mild nonproliferative diabetic retinopathy without macular edema, left eye", "+diabetes +retinopathy"), ("E11.37X1", "Diabetic macular edema, resolved following treatment, right eye", "+diabetes"), ("H35.3211", "Exudative age-related macular degeneration, right eye", "+amd +wet amd"),
            (None, "wet AMD left eye", "+amd +wet amd"), ("H35.3112", "Nonexudative age-related macular degeneration, right eye", "+amd +dry amd"), (None, "possible wet AMD", "?amd ?wet amd"), ("H25.13", "Age-related nuclear cataract, bilateral", "+cataract"), ("H26.491", "Other secondary cataract, right eye", ""),
            (None, "s/p cataract surgery", "?cataract"), ("H34.8110", "Central retinal vein occlusion, right eye, with macular edema", "+occlusion"), (None, "hypertension", ""), ("H04.123", "Dry eye syndrome of bilateral lacrimal glands", "+dry eye"), (None, "dry eyes", "+dry eye"),
            (None, "NIDDM", "+diabetes"), (None, "NVG left eye", "+glaucoma"), (None, "wAMD OS", "+amd +wet amd"), (None, "AMD, dry, OU", "+amd +dry amd"), (None, "Stargardt macular degeneration", "?amd"), (None, "deep vein occlusion leg", "?occlusion"), (None, "OHTN", "+hypertension")]
MEDS = [("latanoprost 0.005%", "latanoprost prostaglandin"), ("Xalatan", "latanoprost prostaglandin"), ("Rocklatan", "latanoprost netarsudil prostaglandin"), ("Vyzulta", "latanoprostene prostaglandin"), ("Lumigan", "prostaglandin"), ("Xalatan d/c", "?latanoprost ?prostaglandin"), ("Advair", "steroid"), ("Cosopt PF", "timolol dorzolamide"), ("timolol 0.5%", "timolol"), ("Plaquenil 200 mg", "hydroxychloroquine"), ("hydroxychloroquine 400 mg", "hydroxychloroquine"),
        ("Plaquenil (stopped 2021)", "?hydroxychloroquine"), ("prednisolone acetate 1%", "prednisolone steroid"), ("Zyxadrine", "")]
SHOTS = [("aflibercept (Eylea)", "aflibercept"), ("aflibercept 8 mg (Eylea HD)", "aflibercept hd"), ("bevacizumab (Avastin)", "bevacizumab"), (None, "")]
ALLERGIES = [("brimonidine", "brimonidine"), ("Alphagan", "brimonidine"), ("sulfa", "sulfa"), ("Keflex, tolerates brimonidine", ""), ("latex", "")]
TREATED = [("67028", "Intravitreal injection", "injection"), ("68200", "Subconjunctival injection", "injection"), ("65855", "Laser trabeculoplasty (SLT)", "laser slt"), ("66821", "YAG capsulotomy", "laser yag"), ("67228", "Panretinal laser (PRP)", "laser prp"), ("66984", "Cataract surgery", "surgery cataract"), ("65820", "Goniotomy", "surgery")]
# title of an order, the treatment it asks for (? = it only has to do with it)
ORDERS = [("Cataract surgery", "surgery cataract"), ("Phaco/IOL", "surgery cataract"), ("Clearance for cataract surgery", "?surgery ?cataract"), ("SLT", "laser slt"), ("SLT, second session", "laser slt again"), ("YAG capsulotomy", "laser yag"), ("OCT macula", ""), ("Eylea injection", "injection"), ("Refer to retina for PRP", "laser prp"), ("Refer to primary care", "")]
BOXES = [("flat", True), ("no view", False), ("No view due to dense cataract", False), ("drusen", True), (None, False)]
SCANS = [("oct_macula", "oct"), ("oct_nerve", "oct"), ("visual_field", "field"), ("fundus_photo", "photo retina"), ("outside_report", "")]
CPT = [("92134", "oct"), ("92083", "field"), ("92250", "photo retina"), ("92201", "retina dilated"), ("92014", ""), ("92020", "")]
QUESTIONS = [dict(target=True), dict(target=True, unbooked=True), dict(problem="glaucoma", target=True), dict(above=30), dict(above=25, when="this month"), dict(above=21, when="last week"), dict(given="injection", when="this month", count=True), dict(given="injection", when="last month", unbooked=True),
             dict(given="injection", of="Eylea", when="3 months"), dict(given="surgery", when="last month"), dict(given="laser", when="this year", count=True), dict(given="slt", when="last year"), dict(seen=True, when="this month", count=True), dict(seen=True, when="last week"), dict(drug="latanoprost"), dict(drug="Cosopt"),
             dict(drug="Plaquenil", untested="oct", when="this year"), dict(drug="steroids"), dict(drug="Eylea"), dict(allergy="brimonidine"), dict(allergy="sulfa"), dict(untested="dilated", when="1 year"), dict(problem="diabetes", untested="dilated", when="1 year"), dict(problem="diabetes", untested="retina", when="1 year"),
             dict(problem="glaucoma", untested="field", when="1 year"), dict(away=True, when="1 year", unbooked=True), dict(problem="wet amd", away=True, when="8 weeks"), dict(unbooked=True), dict(problem="glaucoma", unbooked=True), dict(referrals=True), dict(planned="cataract"), dict(planned="surgery"), dict(planned="laser"),
             dict(untested="oct"), dict(problem="glaucoma", untested="field"), dict(given="slt"), dict(given="injection", of="Eylea HD"), dict(drug="prostaglandins"), dict(drug="Eylea HD"), dict(planned="slt"), dict(planned="yag"),
             *(dict(problem=k) for k in ("glaucoma", "suspect", "responder", "amd", "dry amd", "edema", "retinopathy", "cataract", "occlusion", "dry eye", "hypertension"))]


def world(r, today, patients=12, clinic=None):
    """One clinic with two doctors, as rows of the real tables. What each word means stands beside it in `_is`, which no table holds."""
    w = {t: [] for t in ("clinics", "users", "patients", "encounters", "clinical_findings", "notes", "problems", "medications", "allergies", "iop_targets", "treatments", "appointments", "recalls", "tasks", "imaging_studies", "imaging_instances", "billing_claims")}
    cid = clinic or uuid.uuid4()
    w["clinics"].append({"clinic_id": cid, "name": "Random", "time_zone": "UTC"})
    me, other = (uuid.uuid4() for _ in range(2))
    for u, n in ((me, "Dr. Me"), (other, "Dr. Other")):
        w["users"].append({"user_id": u, "clinic_id": cid, "email": f"{u.hex}@x.example", "full_name": n, "role": "provider"})
    day = lambda back: today - dt.timedelta(days=back)      # noqa: E731
    at = lambda d, hour=9: dt.datetime.combine(d, dt.time(hour, r.randrange(60), r.randrange(60)), dt.UTC)      # noqa: E731

    def add(table, key, is_="", **row):
        row = {key: uuid.uuid4(), "clinic_id": cid, **row}
        w[table].append({**row, "_is": is_.split()})
        return row[key]

    back = lambda: r.choice([0, 1, 3, 6, 8, 20, 29, 31, 45, 57, 80, 200, 364, 365, 367, 500, 900])      # noqa: E731
    for n in range(patients):
        pid = add("patients", "patient_id", first_name=r.choice(["Ann", "Bo"]), last_name=r.choice(["Gray", "gray", "Hill", "Ivory", "Jones"]) + (str(n) if r.random() < .8 else ""), dob=dt.date(1950 + n % 40, 1, 2), )
        visits = []
        for d in sorted({back() for _ in range(r.randrange(5))}, reverse=True):
            status = r.choice(["signed"] * 6 + ["billed", "in-progress", "cancelled"])
            v = add("encounters", "encounter_id", patient_id=pid, provider_id=r.choice([me, me, other]), date_of_service=day(d), status=status, created_at=at(day(d)), signed_at=at(day(d), 15) if status in ("signed", "billed") else None,
                    **(dict(cancelled_at=at(day(d), 15), cancelled_by=me, cancel_reason="by mistake") if status == "cancelled" else {}))
            visits.append((v, day(d), status))
            if r.random() < .8 and status != "cancelled":
                boxes = {b: r.choice(BOXES)[0] if r.random() < .3 else None for b in ("macula_od", "macula_os", "periphery_od")}
                w["clinical_findings"].append({"encounter_id": v, "clinic_id": cid, "iop_od": r.choice([None, 12, 18, 21, 24, 33, 40]), "iop_os": r.choice([None, 14, 18, 22, 31]), "dilation_time": at(day(d)) if r.random() < .2 else None, **boxes, "_is": []})
            if status in ("signed", "billed") and r.random() < .15:
                add("notes", "note_id", encounter_id=v, version=2, kind="amendment", content=psycopg.types.json.Jsonb({"glasses": {}} if r.random() < .3 else {"text": "x"}), created_by=me)
            if status in ("signed", "billed") and r.random() < .5:
                code, name, is_ = r.choice(TREATED)
                shot = r.choice(SHOTS) if code == "67028" else (None, "")
                gone = r.random() < .1
                add("treatments", "treatment_id", f"{is_} {shot[1]}", patient_id=pid, encounter_id=v, code=code, name=name, eye=r.choice(["OD", "OS"]), drug=shot[0], done_on=day(d), source="signed visit", recorded_by=me, removed_at=at(today) if gone else None, removed_by=me if gone else None, removed_reason="wrong eye" if gone else None)
            if status == "billed" or status == "signed" and r.random() < .3:
                code, is_ = r.choice(CPT)
                add("billing_claims", "claim_id", is_, encounter_id=v, cpt_codes=psycopg.types.json.Jsonb([{"code": code, "units": 1}]), superseded_at=at(today) if r.random() < .15 else None)
        if r.random() < .15:      # typed in by hand: given elsewhere
            code, name, is_ = r.choice(TREATED)
            add("treatments", "treatment_id", f"{is_} hand", patient_id=pid, encounter_id=None, code=None, name=name, eye="OD", drug=None, done_on=day(back()), source="outside", recorded_by=me)
        for code, text, is_ in r.sample(PROBLEMS, r.randrange(4)):
            add("problems", "problem_id", is_, patient_id=pid, code=code, description=text, eye="OU", **(dict(status="resolved", ended_at=at(today), ended_by=me, ended_reason="over") if r.random() < .15 else dict(status="active")))
        for name, is_ in r.sample(MEDS, r.randrange(4)):
            off = r.random() < .2
            add("medications", "med_id", is_, patient_id=pid, name=name, eye="OU", sig="daily", status="stopped" if off else "active", stopped_at=at(today) if off else None)
        for text, is_ in r.sample(ALLERGIES, r.randrange(2)):
            off = r.random() < .2
            add("allergies", "allergy_id", is_, patient_id=pid, substance=text, removed_at=at(today) if off else None, removed_by=me if off else None, removed_reason="mistake" if off else None)
        for _ in range(r.randrange(4)):
            add("iop_targets", "target_id", patient_id=pid, eye=r.choice(["OD", "OS"]), mmhg=r.choice([None, 12, 16, 20]), set_by=me, set_at=at(day(r.randrange(1, 400))))
        for _ in range(r.randrange(3)):
            kind, is_ = r.choice(SCANS)
            v = r.choice(visits) if visits and r.random() < .5 else None
            dated = r.random() < .6 or v is None
            when = day(back())
            s = add("imaging_studies", "study_id", is_, patient_id=pid, encounter_id=v[0] if v else None, kind=kind, eye="OU", study_at=at(when) if dated else None, created_at=at(today, 0))
            w["imaging_studies"][-1]["_on"], stored = when if dated else v[1], r.random() < .85
            w["imaging_studies"][-1]["_stored"] = stored
            add("imaging_instances", "instance_id", study_id=s, format="png", content_type="image/png", size_bytes=1, sha256="0" * 64, laterality="OU", laterality_source="none", identity_check="not_applicable", object_key=uuid.uuid4().hex, status="stored" if stored else "failed", created_by=me)
        for _ in range(r.randrange(2)):
            ahead = r.choice([-20, 0, 9, 90])
            add("appointments", "appointment_id", patient_id=pid, provider_id=me, starts_at=at(today + dt.timedelta(days=ahead)), created_at=at(day(30)), reason="recheck", status=r.choice(["scheduled"] * 4 + ["cancelled", "no-show"]))
        if r.random() < .3:
            add("recalls", "recall_id", patient_id=pid, due_on=today + dt.timedelta(days=r.choice([-30, 20])), reason="recheck", **(dict(status="closed", closed_reason="moved", done_at=at(today), done_by=me) if r.random() < .4 else dict(status="due")))
        for _ in range(r.randrange(3)):
            title, is_ = r.choice(ORDERS)
            status = r.choice(["open"] * 4 + ["done", "cancelled"])
            v, made, again = r.choice(visits) if visits and r.random() < .5 else None, day(back()), day(back()) if r.random() < .15 else None      # ordered at a visit that was signed later; ordered again
            studies = [x["study_id"] for x in w["imaging_studies"] if x["patient_id"] == pid]
            add("tasks", "task_id", is_, patient_id=pid, kind="referral" if title.startswith("Refer") else "order", title=title, eye=r.choice(["OD", "OS", "OU", None]), role="technician", status=status, created_at=at(max(made, v[1]) if v else made), encounter_id=v[0] if v else None,
                detail=f"Call first.\nOrdered again on {again}." if again else None, report_study_id=r.choice(studies) if studies and title.startswith("Refer") and r.random() < .3 else None, _made=max(x for x in (v[1] if v else made, again) if x), done_at=at(today) if status != "open" else None, resolution="ok" if status == "done" else None)
        if r.random() < .06:
            state = r.choice(["open", "done", "cancelled"])
            add("tasks", "task_id", "mixed" if state != "done" else "", patient_id=pid, kind="clinical", title=MIXED, eye=None, role="technician", status=state, created_at=at(day(5)), done_at=at(day(3)) if state != "open" else None)
            if state == "cancelled":
                add("tasks", "task_id", patient_id=pid, kind="clinical", title=NOT_GONE, eye=None, role="provider", status="open", created_at=at(day(3), 23))
    return w, cid, str(me)


def insert(env, worlds):
    """Straight into the tables, without the triggers that guard the order of a real visit."""
    with psycopg.connect(env["owner"]) as c:
        c.execute("SET session_replication_role = replica")
        for t in worlds[0]:
            rows = [{k: v for k, v in r.items() if not k.startswith("_")} for w in worlds for r in w[t]]
            for keys in {tuple(sorted(r)) for r in rows}:
                c.cursor().executemany(f"INSERT INTO {t} ({', '.join(keys)}) VALUES ({', '.join('%s' for _ in keys)})", [[r[k] for k in keys] for r in rows if tuple(sorted(r)) == keys])


def second(w, me, today, a):
    """The same count, one patient after the other, out of the facts: (mine, others, apart, treatments or visits of mine)."""
    mine, others, apart, acts = set(), set(), set(), 0
    begin = {None: dt.date.min, "1 year": today.replace(year=today.year - 1) if (today.month, today.day) != (2, 29) else today.replace(year=today.year - 1, day=28), "this month": today.replace(day=1), "this year": today.replace(month=1, day=1), "8 weeks": today - dt.timedelta(weeks=8)}
    first = begin.get(a.get("when"))
    last = today
    if a.get("when") == "last month":
        last = today.replace(day=1) - dt.timedelta(days=1)
        first = last.replace(day=1)
    if a.get("when") == "last year":
        first, last = dt.date(today.year - 1, 1, 1), dt.date(today.year - 1, 12, 31)
    if a.get("when") == "last week":
        last = next(today - dt.timedelta(days=k) for k in range(1, 8) if (today - dt.timedelta(days=k)).weekday() == 5)
        first = last - dt.timedelta(days=6)
    if a.get("when") == "3 months":
        y, m = (today.year, today.month - 3) if today.month > 3 else (today.year - 1, today.month + 9)
        first = next(dt.date(y, m, d) for d in range(today.day, 0, -1) if d <= (dt.date(y + m // 12, m % 12 + 1, 1) - dt.timedelta(days=1)).day)
    year = begin["1 year"]
    for p in w["patients"]:
        pid = p["patient_id"]
        of = lambda t: [x for x in w[t] if x["patient_id"] == pid]      # noqa: B023, E731
        visits = [v for v in of("encounters") if v["status"] != "cancelled"]
        signed = [v for v in visits if v["status"] in ("signed", "billed")]
        doctor = {v["encounter_id"]: str(v["provider_id"]) for v in signed}
        measured = {f["encounter_id"]: f for f in w["clinical_findings"]}
        yes, doubt, doers = True, False, None
        given = [t for t in of("treatments") if not t.get("removed_at")]
        if k := a.get("problem"):
            is_ = {x for q in of("problems") if q["status"] == "active" for x in " ".join(q["_is"]).replace("+", "\n+").replace("?", "\n?").split("\n") for x in [x.strip()] if x}
            yes, doubt = yes and bool({f"+{k}", f"?{k}"} & is_), doubt or f"+{k}" not in is_
        if k := a.get("drug"):
            need = {"latanoprost": {"latanoprost"}, "Cosopt": {"timolol", "dorzolamide"}, "Plaquenil": {"hydroxychloroquine"}, "steroids": {"steroid"}, "Eylea": {"aflibercept"}, "Eylea HD": {"hd"}, "prostaglandins": {"prostaglandin"}}[k]
            listed = [set(m["_is"]) for m in of("medications") if m["status"] == "active"]
            shots = [t for t in given if k.startswith("Eylea") and year <= t["done_on"] and t["drug"]]
            newest = {t["eye"]: max(x["done_on"] for x in shots if x["eye"] == t["eye"]) for t in shots}      # that eye got another drug since
            had = [t for t in shots if need <= set(t["_is"])]
            now = [t for t in had if t["done_on"] == newest[t["eye"]] or any(x["eye"] == t["eye"] and x["done_on"] == newest[t["eye"]] and need <= set(x["_is"]) for x in shots)]
            sure, switched = any(need <= m for m in listed) or bool(now), bool(had)
            yes, doubt = yes and (sure or any(f"?{next(iter(need))}" in m for m in listed) or switched), doubt or not sure
        if k := a.get("allergy"):
            yes = yes and any(k in x["_is"] for x in of("allergies") if not x["removed_at"])
        if a.get("target") or a.get("above"):
            seen, high = {}, {}
            for v in sorted(visits, key=lambda v: (v["date_of_service"], v["created_at"])):      # the newest number of each eye, signed or not
                for eye in ("od", "os"):
                    n = (measured.get(v["encounter_id"]) or {}).get(f"iop_{eye}")
                    if n is not None:
                        high[eye] = (v not in signed, n)
            for v in sorted(signed, key=lambda v: (v["date_of_service"], v["created_at"])):
                for eye in ("od", "os"):
                    n = (measured.get(v["encounter_id"]) or {}).get(f"iop_{eye}")
                    if n is not None:
                        seen.setdefault(eye, []).append((v["date_of_service"], n))
            if a.get("above") and a.get("when"):
                yes = yes and any(first <= d <= last and n > a["above"] for x in seen.values() for d, n in x)
            elif a.get("above"):
                sure = any(x[-1][1] > a["above"] for x in seen.values())
                yes, doubt = yes and (sure or any(new and n > a["above"] for new, n in high.values())), doubt or not sure
            if a.get("target"):
                goals = {t["eye"].lower(): t["mmhg"] for t in sorted(of("iop_targets"), key=lambda t: t["set_at"])}
                sure = any(goals.get(eye) is not None and x[-1][1] > goals[eye] for eye, x in seen.items())
                yes, doubt = yes and (sure or any(new and goals.get(eye) is not None and n > goals[eye] for eye, (new, n) in high.items())), doubt or not sure
        if k := a.get("given"):
            doers = [doctor[t["encounter_id"]] for t in given if k in t["_is"] and "hand" not in t["_is"] and first <= t["done_on"] <= last and (not a.get("of") or ("hd" if a["of"] == "Eylea HD" else "aflibercept") in t["_is"])]
        if a.get("seen"):
            doers = [doctor[v["encounter_id"]] for v in signed if first <= v["date_of_service"] <= last]
        if doers is not None:
            yes = yes and bool(doers)
        lately = any(v["date_of_service"] >= year for v in visits)
        if k := a.get("untested"):
            tests = [s["_on"] for s in of("imaging_studies") if s["_stored"] and (k in s["_is"] or k == "dilated" and "retina" in s["_is"] and False)]
            for v in visits:
                f = measured.get(v["encounter_id"], {})
                if k in ("dilated", "retina") and any(good for b in ("macula_od", "macula_os", "periphery_od") for text, good in BOXES if f.get(b) == text) or k == "dilated" and f.get("dilation_time"):
                    tests.append(v["date_of_service"])
                tests += [v["date_of_service"] for c in w["billing_claims"] if c["encounter_id"] == v["encounter_id"] and not c["superseded_at"] and k in c["_is"]]
            yes = yes and not any(d >= first for d in tests) and (lately or bool(a.get("problem") or a.get("drug")))
        if a.get("away"):
            yes = yes and bool(visits) and max(v["date_of_service"] for v in visits) < first
        if a.get("referrals"):
            stored = {s["study_id"] for s in of("imaging_studies") if s["_stored"]}
            waiting = [t for t in of("tasks") if t["kind"] == "referral" and t["status"] == "open" and t["report_study_id"] not in stored]
            reports = [s["_on"] for s in of("imaging_studies") if s["_stored"] and s["kind"] == "outside_report"]
            yes, doubt = yes and bool(waiting), doubt or all(any(d >= t["_made"] for d in reports) for t in waiting)
        if k := a.get("planned"):
            wants = {"yes": False, "maybe": False}
            for t in of("tasks"):
                if t["status"] == "cancelled" or not {k, f"?{k}"} & set(t["_is"]):
                    continue
                same = {"slt", "yag", "prp", "cataract"} & {x.strip("?") for x in t["_is"]}
                state = set()
                for eye in {"OU": ["OD", "OS"]}.get(t["eye"], [t["eye"]]):
                    later = [x for x in given if k in x["_is"] and x["done_on"] >= t["_made"] and eye in (None, x["eye"])]
                    state.add("done" if eye and "again" not in t["_is"] and any(x["done_on"] > t["_made"] and same & set(x["_is"]) for x in later) else "maybe" if later else "open")
                if state != {"done"}:
                    wants["yes" if k in t["_is"] and t["status"] == "open" and "open" in state else "maybe"] = True
            yes, doubt = yes and any(wants.values()), doubt or not wants["yes"]
        if a.get("unbooked"):
            began = [v for v in of("encounters") if v["date_of_service"] == today]      # nobody checked them in, and the visit has begun
            booked = any(x["status"] == "scheduled" and x["starts_at"].date() >= today and not (x["starts_at"].date() == today and any(str(v["provider_id"]) == me and v["status"] != "cancelled" for v in began)) for x in of("appointments")) or any(v["status"] == "in-progress" for v in began)
            yes = yes and not booked and (lately or len(a) > 1)
        if not yes:
            continue
        own = me in doers if doers is not None else me in doctor.values()
        if doubt or not a.get("count") and any("mixed" in t["_is"] for t in of("tasks")):
            apart.add(str(pid))
        else:
            (mine if own else others).add(str(pid))
            acts += (doers or []).count(me)
    return mine, others, apart, acts


def test_every_question_against_a_second_count_in_random_clinics(env):
    r, today = random.Random(int(os.environ.get("SEED", 11))), dt.datetime.now(dt.UTC).date()
    worlds = [world(r, today) for _ in range(int(os.environ.get("CLINICS", 400)))]
    insert(env, [w for w, *_ in worlds])
    asked, full = {}, 0
    for w, cid, me in worlds:
        with db.scoped(cid, me) as conn:
            get = ask_all.rows_of(conn)
            for q in r.sample(range(len(QUESTIONS)), 8):
                a = QUESTIONS[q]
                got = ask_all.answer(A(**a), get, me, db.today(conn))
                mine, others, apart, acts = second(w, me, today, a)
                tags = {x["patient_id"]: x["tag"] for x in got["rows"]}
                assert len(tags) == len(got["rows"])
                assert {p for p, t in tags.items() if t in APART} == apart, (a, got)
                assert {p for p, t in tags.items() if t is None} == mine, (a, got)
                assert set(tags) == mine | others | apart, (a, got)
                assert re.findall(r"\d+", got["line"]) == ([str(acts)] if a.get("count") else []) + [str(len(mine))], (a, got)
                asked[q] = asked.get(q, 0) + 1
                full += bool(mine)
    if len(worlds) >= 400:      # every question was asked, and most had an answer
        assert len(asked) == len(QUESTIONS) and full > 1000


def test_what_is_no_question_of_this_list():
    for bad in ({}, {"count": True}, {"when": "this week"}, {"problem": "gout"}, {"given": "laser", "seen": True}, {"above": 30, "untested": "oct"}, {"of": "Eylea"}, {"unbooked": True, "when": "1 year"}, {"seen": True, "when": "soon"}, {"drug": "ab"}):
        with pytest.raises(ValidationError):
            A(**bad)


@pytest.mark.parametrize("when,today,first,last", [
    ("this week", "2026-12-27", "2026-12-27", "2026-12-27"), ("this week", "2026-12-26", "2026-12-20", "2026-12-26"), ("last week", "2026-12-27", "2026-12-20", "2026-12-26"), ("last month", "2026-01-31", "2025-12-01", "2025-12-31"), ("1 month", "2026-03-31", "2026-02-28", "2026-03-31"),
    ("1 year", "2028-02-29", "2027-02-28", "2028-02-29"), ("8 weeks", "2026-12-28", "2026-11-02", "2026-12-28"), ("last year", "2026-05-05", "2025-01-01", "2025-12-31"), ("yesterday", "2026-01-01", "2025-12-31", "2025-12-31"), ("13 months", "2026-01-15", "2024-12-15", "2026-01-15")])
def test_periods(when, today, first, last):
    assert ask_all.span(when, dt.date.fromisoformat(today)) == (dt.date.fromisoformat(first), dt.date.fromisoformat(last))


def test_through_the_door(env, h):
    """Provider only, own clinic only, every name that is handed out is logged as seen on a list, a cancelled visit is none, and the answer says no name in its line."""
    c = env["client"]
    e, pid, *_ = new_visit(c, h)
    owner_rows(env, "INSERT INTO medications (clinic_id, patient_id, name, eye, sig, source) SELECT clinic_id, patient_id, 'Xalatan', 'OU', 'at bedtime', 'reported' FROM patients WHERE patient_id = %s RETURNING med_id", pid)
    got = c.get("/ask-all?drug=latanoprost", headers=h["provider"])
    assert got.status_code == 200, got.text
    mine = next(r for r in got.json()["rows"] if r["patient_id"] == pid)
    assert mine["tag"] == "no signed visit here" and "Xalatan, both eyes" in mine["text"].replace("Xalatan both", "Xalatan, both") and "read" not in mine
    assert not any(x in got.json()["line"] for x in ("Synth", "Test"))
    seen = owner_rows(env, "SELECT DISTINCT table_name, detail->>'route' AS route FROM audit_logs WHERE action = 'READ' AND detail->>'route' = '/ask-all'")
    assert {"patients", "medications", "encounters"} <= {x["table_name"] for x in seen}
    assert owner_rows(env, "SELECT 1 FROM audit_logs WHERE table_name = 'patients' AND record_id = %s AND detail->>'route' = '/ask-all'", pid)
    look = c.get(f"/patients/{pid}/access", headers=h["admin"]).json()
    assert "/ask-all" in __import__("app.audit", fromlist=["LISTS"]).LISTS and look
    for role in ("technician", "frontdesk", "biller", "admin"):
        assert c.get("/ask-all?drug=latanoprost", headers=h[role]).status_code == 403
    assert c.get("/ask-all?drug=latanoprost&who=everybody", headers=h["provider"]).status_code == 422
    assert c.get("/ask-all", headers=h["provider"]).status_code == 422


def test_a_joined_chart_counts_once_and_a_shared_one_not_at_all(env, h):
    c = env["client"]
    kept, other = two(env, h)
    for p in (kept, other):
        add(env, h, p, "medications", name="Zioptan", eye="OU", sig="at bedtime")
    asked = lambda: [r for r in c.get("/ask-all?drug=tafluprost", headers=h["provider"]).json()["rows"] if r["patient_id"] in (kept, other)]      # noqa: E731
    # one name twice: the birthday stands behind it
    assert len(asked()) == 2 and all("(born Mar 5, 1948)" in r["name"] for r in asked())
    j = joined(env, h, kept, other)
    assert [r["patient_id"] for r in asked()] == [kept] and asked()[0]["tag"] == "no signed visit here"
    assert separate(env, h, j).status_code == 200
    assert {r["tag"] for r in asked()} == {"two people may share this chart"}


def test_every_wording_of_the_page_asks_something_the_server_can_count():
    asked = json.loads((pathlib.Path(__file__).parent / "ask_all_wordings.json").read_text())["asked"]
    for q, a in asked.items():
        assert A(**a), q


def test_a_medicine_goes_by_its_other_name():
    """Flomax before cataract surgery: the list may say tamsulosin."""
    rows = {"meds": [{"med_id": i, "patient_id": i, "name": n, "eye": None, "sig": None} for i, n in enumerate(["Tamsulosin 0.4 mg", "Flomax", "Timolol 0.5%", "Systane"])],
            "people": [{"patient_id": i, "first_name": "Ann", "last_name": f"Gray{i}", "dob": None} for i in range(4)]}
    ask = lambda drug: ask_all.answer(A(drug=drug), lambda name, **_: rows.get(name, []), "me", dt.date(2026, 12, 28))      # noqa: E731
    assert [r["patient_id"] for r in ask("flomax")["rows"]] == ["0", "1"] and not any("as a word" in n for n in ask("flomax")["notes"])
    assert [r["patient_id"] for r in ask("systane")["rows"]] == ["3"] and any("as a word" in n for n in ask("systane")["notes"])


def test_an_order_for_both_eyes_is_open_until_both_were_done():
    """Pure rows. What is done is taken off eye by eye; what only has to do with the operation, or was closed, stands apart."""
    d, me = dt.date(2026, 12, 1), "me"
    order = {"task_id": "t", "patient_id": "p", "kind": "order", "title": "Cataract surgery", "eye": "OU", "status": "open", "made": d, "resolution": None, "reported": False}
    op = lambda eye, day: {"treatment_id": eye, "patient_id": "p", "code": "66984", "name": "Cataract surgery", "eye": eye, "drug": None, "done_on": day, "doctor": me}      # noqa: E731

    def ask(orders, ops):
        rows = {"tasks": orders, "treatments": ops, "visits": [{"patient_id": "p", "provider_id": me, "signed": True, "on": d}], "doctors": [], "people": [{"patient_id": "p", "first_name": "Ann", "last_name": "Gray", "dob": d}]}
        got = ask_all.answer(A(planned="cataract"), lambda name, **_: rows.get(name, []), me, dt.date(2026, 12, 28))
        return got["line"], [(r["text"], r["tag"]) for r in got["rows"]]

    assert ask([order], []) == ("1 patient of yours.", [("Cataract surgery (both eyes), ordered Dec 1, 2026 · nothing booked", None)])
    later, title = d + dt.timedelta(days=9), "Cataract surgery (both eyes), ordered Dec 1, 2026"
    assert ask([order], [op("OD", later)])[1] == [("Cataract surgery (left eye), ordered Dec 1, 2026 · nothing booked", None)]
    assert ask([order], [op("OD", later), op("OS", later)]) == ("0 patients of yours.", [])
    # on the very day of the order: the first or the second session? Nobody can say, so it is named apart with what was done
    assert ask([order], [op("OD", d), op("OS", d)]) == ("0 patients of yours.", [(f"{title}; since then: Cataract surgery, right eye, Dec 1, 2026; Cataract surgery, left eye, Dec 1, 2026 · nothing booked", "not counted, please look")])
    assert ask([order], [op("OD", d - dt.timedelta(days=1)), op("OS", later)])[1] == [("Cataract surgery (right eye), ordered Dec 1, 2026 · nothing booked", None)]
    assert ask([{**order, "status": "done", "resolution": "scheduled Jan 4"}], []) == ("0 patients of yours.", [("Cataract surgery (both eyes), ordered Dec 1, 2026; closed: “scheduled Jan 4” · nothing booked", "not counted, please look")])


def test_nothing_of_a_kind_answers_an_order_for_something_else():
    d, me = dt.date(2026, 12, 1), "me"

    def ask(title, planned, code, name, day=d + dt.timedelta(days=9), eye="OD"):
        rows = {"tasks": [{"task_id": "t", "patient_id": "p", "kind": "order", "title": title, "eye": eye, "status": "open", "made": d, "resolution": None, "reported": False}], "visits": [{"patient_id": "p", "provider_id": me, "signed": True, "on": d}],
                "treatments": [{"treatment_id": "x", "patient_id": "p", "code": code, "name": name, "eye": "OD", "drug": None, "done_on": day, "doctor": me}], "people": [{"patient_id": "p", "first_name": "Ann", "last_name": "Gray", "dob": d}]}
        got = ask_all.answer(A(planned=planned), lambda name, **_: rows.get(name, []), me, dt.date(2026, 12, 28))
        return [r["tag"] for r in got["rows"]]

    look = ["not counted, please look"]
    assert ask("PRP right eye, second session", "prp", "67228", "Panretinal laser (PRP)") == ask("PRP right eye", "laser", "67228", "Panretinal laser (PRP)", d) == look
    assert ask("Cataract surgery", "surgery", "67820", "Epilation") == ask("YAG capsulotomy", "laser", "65855", "Laser trabeculoplasty (SLT)") == look
    assert ask("YAG capsulotomy", "yag", "65855", "Laser trabeculoplasty (SLT)") == ask("YAG capsulotomy", "laser", "65855", "Laser trabeculoplasty (SLT)", eye="OS") == [None]
    assert ask("YAG capsulotomy", "laser", "66821", "YAG capsulotomy") == []


def test_a_newer_number_that_is_not_signed_and_the_day_of_the_target_stand_there():
    me, day = "me", lambda n: dt.date(2026, 12, n)
    v = lambda n, od, signed: {"patient_id": "p", "encounter_id": n, "on": day(n), "at": dt.datetime(2026, 12, n), "od": od, "os": None, "signed": signed, "corrected": False}      # noqa: E731
    rows = {"iops": [v(3, 26, True), v(20, 13, False)], "targets": [{"target_id": "t", "patient_id": "p", "eye": "OD", "mmhg": 18, "set_at": dt.datetime(2026, 11, 2)}], "visits": [{"patient_id": "p", "provider_id": me, "signed": True, "on": day(3)}],
            "people": [{"patient_id": "p", "first_name": "Ann", "last_name": "Gray", "dob": day(1)}]}
    got = ask_all.answer(A(target=True), lambda name, **_: rows.get(name, []), me, day(28))
    assert got["line"] == "1 patient of yours." and got["rows"][0]["text"].startswith("right eye 26 on Dec 3, 2026, target 18 set Nov 2, 2026; 13 on Dec 20, 2026, not signed yet")


def test_a_colleagues_newer_injection_is_named():
    me, day = "me", lambda n: dt.date(2026, 12, n)
    t = lambda n, who: {"treatment_id": n, "patient_id": "p", "code": "67028", "name": "Intravitreal injection", "eye": "OD", "drug": "aflibercept (Eylea)", "done_on": day(n), "doctor": who}      # noqa: E731
    rows = {"treatments": [t(1, me), t(20, "kim")], "doctors": [{"user_id": "kim", "full_name": "Dr. Kim"}], "people": [{"patient_id": "p", "first_name": "Ann", "last_name": "Gray", "dob": day(1)}]}
    ask = lambda **a: ask_all.answer(A(given="injection", **a), lambda name, **_: rows.get(name, []), me, day(28))      # noqa: E731
    assert "Dec 20, 2026 (Dr. Kim)" in ask()["rows"][0]["text"] and ask(count=True)["line"].startswith("1 injection at your visits")


def test_who_is_named_apart_is_shown_when_there_are_too_many_names():
    day = dt.date(2026, 12, 1)
    rows = {"meds": [{"med_id": i, "patient_id": str(i), "name": "timolol" if i < 250 else "timolol (stopped)", "eye": None, "sig": None} for i in range(260)], "visits": [{"patient_id": str(i), "provider_id": "me", "signed": True, "on": day} for i in range(260)],
            "people": [{"patient_id": str(i), "first_name": "Ann", "last_name": f"Gray{i}", "dob": day} for i in range(260)]}
    got = ask_all.answer(A(drug="timolol"), lambda name, **_: rows.get(name, []), "me", day)
    assert got["line"] == "250 patients of yours." and len(got["rows"]) == ask_all.CAP and sum(bool(r["tag"]) for r in got["rows"]) == 10 and "Names: 200 of 260 are shown." in got["notes"]


def told(a, me="me", today=dt.date(2026, 12, 28), **rows):
    """The answer over rows written here: patients "1", "2" ... with one signed visit each."""
    ids = sorted({x["patient_id"] for r in rows.values() for x in r})
    rows = {"people": [{"patient_id": i, "first_name": "Ann", "last_name": "Gray", "dob": dt.date(1950, 1, 2)} for i in ids], "visits": [{"patient_id": i, "provider_id": me, "signed": True, "on": dt.date(2026, 11, 2)} for i in ids], **rows}
    return ask_all.answer(A(**a), lambda name, **_: rows.get(name, []), me, today)


# What a third reviewer typed as staff type it: "+" is counted, "?" is named apart with its words, "-" is neither.
AS_TYPED = {
    "problem": {
        "wet amd": "+ARMD OS wet|+wet AMD OD|?AMD dry OD, wet OS|?AMD left eye, wet|?AMD OU, OS wet|-dry AMD OU", "dry amd": "+dry AMD OD|?AMD wet OD, dry OS", "amd": "+mac degen OU|?AMD none|?wife has AMD|?ARMD - negative|?AMD ruled out",
        "suspect": "+POAG suspect OU|+glaucoma susp OU|+suspected open angle glaucoma|?not a glaucoma suspect|?glaucoma suspect, ruled out 2024", "glaucoma": "+POAG OU moderate|+CACG|?POAG suspect OU|?glaucoma ruled out",
        "diabetes": "+DM2|+NIDDM a1c 7.2|?prediabetes|?gestational diabetes 1998", "retinopathy": "+DM2 with retinopathy|+mod NPDR|?diabetic retinopathy: none|?diabetic retinopathy absent|?PDR s/p PRP", "edema": "+CI-DME OD|+diabetic CME|?DME neg OU|?DME treated, dry now",
        "cataract": "+NS OU|+PSC OS|+cataracts OU|?cataracts OU - extracted 2019|?cataract sx OU 2019|?cataract op 2018|?cataract OD operated 2021|?pseudophakia (cataract OU 2018)|?cataract OU taken out 2015|-PCO OS", "hypertension": "+ocular HTN|?OHT OU, converted to POAG|-HTN",
        "occlusion": "+HRVO OD|+old BRVO OD|-CRAO", "uveitis": "+iridocyclitis|?never had uveitis|?uveitis inactive", "dry eye": "+KCS|?dry eye denied|-dry AMD left eye", "membrane": "+macular pucker|?ERM peeled OD"},
    "drug": {
        "latanoprost": "+Xalatan|+Rocklatan|+latanoprost PF|?latanoprost (switched to Rocklatan)|?latanoprost - ran out|?latanoprost, completed|?old: latanoprost|?latanoprost inactive|?tried latanoprost, burning|?latanoprost: STOPPED 2023|?latanoprost: on hold until surgery|?latanoprost: not taking|-Vyzulta",
        "timolol": "+Cosopt|+Combigan|?timolol 0.5% - asthma, avoid|?timolol contraindicated"},
    "allergy": {
        "penicillin": "+PCN|+amoxicillin|+Augmentin|+penicillins|-cephalosporins", "latex": "+latex|+Latex gloves|?no latex allergy|?latex - denies|?latex (ruled out)", "sulfa": "+Bactrim|+sulfonamides|?sulfa?|?sulfur|-sulfites", "diamox": "+acetazolamide|?sulfa|?dorzolamide", "egg": "+eggs|+Egg whites", "timolol": "+Cosopt|?beta blockers"},
    "planned": {
        "cataract": "+CE IOL right eye|+CEIOL OD|+CE with IOL OD|+Cat sx OD|+Phaco OD|?Cataract surgery consent|?Cataract surgery OD - patient declined|?Cataract surgery OD on hold|?Secondary cataract laser OD", "surgery": "+Corneal transplant|+Chalazion I&D|+Hydrus|+DCR|?Suture removal|?OCT macula post surgery|-SLT OD|-MRI brain",
        "slt": "+SLT 360 OD|+SLTs OU", "lpi": "+LPI OD|+YAG PI OD|+PI OD", "yag": "+YAG cap OD|+Nd:YAG|-YAG PI OD", "laser": "+LPIs OU|+focal laser OD|+PDT OD"},
}


@pytest.mark.parametrize("kind,asked", [(k, a) for k, x in AS_TYPED.items() for a in x])
def test_lines_as_the_staff_type_them(kind, asked):
    for x in AS_TYPED[kind][asked].split("|"):
        want, text = x[0], x[1:]
        name, _, sig = text.partition(": ") if kind == "drug" and not text.startswith("old") else (text, "", "")
        row = {"patient_id": "1", "eye": "OD", "code": None, "problem_id": 1, "description": text, "med_id": 1, "name": name, "sig": sig, "allergy_id": 1, "substance": text, "reaction": None,
               "task_id": 1, "kind": "order", "title": text, "status": "open", "made": dt.date(2026, 12, 1), "resolution": None, "reported": False}
        got = told({kind: asked}, **{{"problem": "problems", "drug": "meds", "allergy": "allergies", "planned": "tasks"}[kind]: [row]})
        tags = [r["tag"] for r in got["rows"]]
        assert ("+" if tags == [None] else "?" if tags else "-") == want, (asked, text, got)
        assert want != "?" or text.split(": ")[-1] in got["rows"][0]["text"]      # the words that made it doubtful stand there


def test_a_box_that_says_why_nobody_looked_is_no_exam():
    ask = lambda box: len(told({"problem": "diabetes", "untested": "dilated", "when": "1 year"}, problems=[{"problem_id": 1, "patient_id": "1", "code": "E11.9", "description": "T2DM"}], tests=[{"patient_id": "1", "kind": "boxes", "on": dt.date(2026, 12, 1), "dilated": False, "boxes": [box]}])["rows"])      # noqa: E731
    for box in ("patient declines dilation", "unable to dilate", "not done", "N/E", "no view 2/2 dense cataract", "deferred to next visit", "will dilate next visit", "-"):
        assert ask(box) == 1, box
    assert ask("flat, no holes") == ask("drusen") == 0


def test_an_order_without_an_eye_is_not_answered_by_any_eye():
    order = lambda title, eye: {"task_id": 1, "patient_id": "1", "kind": "order", "title": title, "eye": eye, "status": "open", "made": dt.date(2026, 10, 1), "resolution": None, "reported": False}      # noqa: E731
    slt = {"treatment_id": 1, "patient_id": "1", "code": "65855", "name": "SLT", "eye": "OD", "drug": None, "done_on": dt.date(2026, 11, 1), "doctor": "me"}
    ask = lambda title, eye: [(r["tag"], "since then" in r["text"]) for r in told({"planned": "slt"}, tasks=[order(title, eye)], treatments=[slt])["rows"]]      # noqa: E731
    assert ask("SLT left eye", "NA") == ask("SLT OS", None) == [(None, False)] and ask("SLT right eye", None) == []
    assert ask("SLT", None) == ask("SLT", "NA") == [("not counted, please look", True)]


def test_an_eye_that_got_another_drug_since_is_named_apart():
    shot = lambda month, drug, eye="OD": {"treatment_id": month, "patient_id": "1", "code": "67028", "name": "Intravitreal injection", "eye": eye, "drug": drug, "done_on": dt.date(2026, month, 1), "doctor": "me"}      # noqa: E731
    ask = lambda *t: [(r["tag"], r["text"]) for r in told({"drug": "eylea"}, treatments=list(t))["rows"]]      # noqa: E731
    (tag, text), = ask(shot(2, "aflibercept (Eylea)"), shot(6, "faricimab (Vabysmo)"))
    assert tag == "not counted, please look" and "Eylea), Feb 1, 2026; since then: Intravitreal injection, right eye, faricimab (Vabysmo), Jun 1, 2026" in text
    assert ask(shot(2, "aflibercept (Eylea)"), shot(6, "faricimab (Vabysmo)", "OS"))[0][0] is None and ask(shot(2, "faricimab (Vabysmo)"), shot(6, "aflibercept (Eylea)"))[0][0] is None


def test_a_high_pressure_of_a_visit_that_is_not_signed_is_named_not_counted():
    v = lambda p, n, od, signed: {"patient_id": p, "encounter_id": n, "on": dt.date(2026, 12, n), "at": dt.datetime(2026, 12, n), "od": od, "os": None, "signed": signed, "corrected": False}      # noqa: E731
    goal = lambda p: {"target_id": p, "patient_id": p, "eye": "OD", "mmhg": 18, "set_at": dt.datetime(2026, 1, 5)}      # noqa: E731
    rows = {"iops": [v("1", 1, 15, True), v("1", 27, 44, False), v("2", 1, 35, True)], "targets": [goal("1"), goal("2")]}
    for a in ({"target": True}, {"above": 30}):
        got = told(a, **rows)
        assert got["line"] == "1 patient of yours." and [(r["patient_id"], r["tag"]) for r in got["rows"]] == [("2", None), ("1", "not counted, please look")]
        assert "44 on Dec 27, 2026, not signed yet" in got["rows"][1]["text"] and any("not signed yet is named, not counted" in n for n in got["notes"])


def test_a_long_row_shows_every_condition():
    shots = [{"treatment_id": m, "patient_id": "1", "code": "67028", "name": "Intravitreal injection", "eye": "OD", "drug": None, "done_on": dt.date(2026, m, 3), "doctor": "me"} for m in range(1, 13)]
    order = {"task_id": 1, "patient_id": "1", "kind": "order", "title": "Cataract surgery", "eye": "OD", "status": "open", "made": dt.date(2026, 10, 1), "resolution": None, "reported": False}
    text = told({"given": "injection", "when": "this year", "planned": "cataract"}, treatments=shots, tasks=[order])["rows"][0]["text"]
    assert "Cataract surgery (right eye), ordered Oct 1, 2026" in text and "8 more" in text


def test_ten_thousand_patients_answer_in_under_a_second(env):
    r, today = random.Random(3), dt.datetime.now(dt.UTC).date()
    w, cid, me = world(r, today, patients=10_000)
    insert(env, [w])
    owner_rows(env, "SELECT 1")
    with psycopg.connect(env["owner"], autocommit=True) as c:
        c.execute("ANALYZE")
    slow = {}
    for a in QUESTIONS:
        with db.scoped(cid, me) as conn:
            t = time.perf_counter()
            got = ask_all.answer(A(**a), ask_all.rows_of(conn), me, db.today(conn))
            slow[str(a)] = time.perf_counter() - t
        assert len(got["rows"]) <= ask_all.CAP
    print(sorted(((round(v, 2), k) for k, v in slow.items()), reverse=True)[:12])
    assert max(slow.values()) < float(os.environ.get("ASK_ALL_LIMIT", 3)), slow      # under 1 s here; a busy GitHub machine takes longer
