"""The public demo runs the server's own Python in the visitor's browser (Pyodide), so its note maker, its questions and its checks are the real ones.

Nothing of them is written a second time here. The real routes of backend/app are called as plain functions; this file only gives them what a server would:
- stand-ins for the packages a browser page does not need (FastAPI, PostgreSQL, sign-in);
- a database that knows ONE visit: lib/demo.ts (which keeps the made-up clinic in localStorage) sends that visit's rows along with every call, and gets
  back the answer and the rows to store. A question it does not know is an error, never a guess: then the server asks something new, and it belongs in Db.
"""
import contextlib
import datetime as dt
import importlib.abc
import importlib.machinery
import json
import re
import sys
import types
import uuid

# ---------- packages that are not here ----------


class _Anything(type):
    """A class that has every attribute (again such a class) and whose calls lead nowhere: enough to be imported, named in a signature and caught."""
    def __getattr__(cls, name):
        if name.startswith("__"):
            raise AttributeError(name)
        made = _Anything(name, (Exception,), {"__init__": lambda self, *a, **k: None, "__call__": lambda self, *a, **k: a[0] if len(a) == 1 and callable(a[0]) and not k else self,
                                              "__getattr__": lambda self, n: _nothing(n)})
        setattr(cls, name, made)
        return made


def _nothing(name):
    if name.startswith("__"):
        raise AttributeError(name)
    return getattr(_Anything("missing", (), {}), name)()


class _Missing(types.ModuleType):
    __path__ = []

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        value = getattr(_Anything("missing", (), {}), name)
        setattr(self, name, value)
        return value


PACKED = {"app", "pydantic", "pydantic_core", "annotated_types", "typing_inspection", "typing_extensions", *(n.partition(".")[0] for n in sys.modules)}   # and what Pyodide itself has loaded


class _Finder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """Asked first: whatever is no part of Python and is not packed with the demo becomes a stand-in, also where the real package is installed (tests)."""
    def find_spec(self, name, path, target=None):
        top = name.partition(".")[0]
        if top not in PACKED and top not in sys.stdlib_module_names and not top.startswith("_"):
            return importlib.machinery.ModuleSpec(name, self, is_package=True)

    def create_module(self, spec):
        return _Missing(spec.name)

    def exec_module(self, module):
        pass


class HTTPException(Exception):
    def __init__(self, status_code, detail=None, headers=None):
        super().__init__(detail)
        self.status_code, self.detail = status_code, detail


class _Routes:
    """FastAPI() and APIRouter(): a route stays the plain function it is."""
    def __init__(self, *a, **k):
        pass

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *a, **k: lambda f: f


def _plain(x):
    return json.loads(json.dumps(x, default=lambda o: o.model_dump(mode="json") if hasattr(o, "model_dump") else o.isoformat() if hasattr(o, "isoformat") else str(o)))


def _stand_ins():
    sys.meta_path.insert(0, _Finder())
    fastapi, encoders, jsonb = _Missing("fastapi"), types.ModuleType("fastapi.encoders"), types.ModuleType("psycopg.types.json")
    fastapi.HTTPException, fastapi.FastAPI, fastapi.APIRouter, fastapi.Depends = HTTPException, _Routes, _Routes, lambda *a, **k: None
    encoders.jsonable_encoder, jsonb.Jsonb = _plain, lambda x: x
    sys.modules.update({"fastapi": fastapi, "fastapi.encoders": encoders, "psycopg.types.json": jsonb})


_stand_ins()

from pydantic import ValidationError  # noqa: E402

from app import additions, ask_all, assistant_kept, audit, calls, cds, charges, coding, corrections, db, diagnosis_search, drug_check, imaging, join_charts, letters, listen, look_up, main, med_list, next_time, over_time, own_plan_routes as own_plans, papers, physician_drafts, problem_list, recap, said_risks, same_again, scribe, signing, spoken_words, told_meds, told_meds_routes, unchanged, wrong_chart  # noqa: E402

# ---------- the database of one visit ----------


class _Rows(list):
    def fetchone(self):
        return self[0] if self else None

    def fetchall(self):
        return self


class Signable(Exception):
    """/sign reached its first write: nothing it checks is left."""


TASK = dict.fromkeys(("encounter_id", "eye", "due_on", "detail", "resolution", "done_at", "done_by", "call_id", "refill_of", "refill_off", "news")) | {"urgent": False, "cancel_at_pharmacy": False}
USE = dict.fromkeys(("use_kind", "use_words", "use_on", "use_by", "use_encounter"))      # what the patient said about using a listed medicine
COLUMNS = dict.fromkeys((*scribe.Exam.model_fields, "va_sc_od", "va_sc_os", "va_cc_od", "va_cc_os", "iop_od", "iop_os", "dilation_time"))      # of clinical_findings: a box nobody has filled in is there, and empty


class Db:
    def __init__(self, visit: dict):
        self.moment = dt.datetime.now(dt.timezone.utc)      # as in the server's database: everything of one request happens at one moment
        self.v, self.writes, self.unknown = visit, [], None
        if "medications" in visit:      # a line typed in on the chart belongs to no visit
            visit["medications"] = [{"encounter_id": None, **USE, **m} for m in visit["medications"]]
        if "tasks" in visit:
            visit["tasks"] = [{**TASK, **t} for t in visit["tasks"]]

    def execute(self, query, args=()):
        q = " ".join(query.split()) if isinstance(query, str) else ""
        v, ai, wd = self.v, self.v.get("ai_draft"), self.v.get("working")
        if not q:                                  # the only query that is put together from parts: the findings, when every check has passed
            raise Signable
        if (rows := self._refills(q, args)) is not None:
            return _Rows(rows)
        if "'own plans '" in q:      # one visitor: nobody saves at the same moment
            return _Rows()
        if " own_plans " in q:
            return _Rows(self._own_plans(q, args))
        if q.startswith("INSERT INTO assistant_kept"):      # "wrong chart" is over at the visit the words went to
            self.writes.append(["assistant_kept", {"encounter_id": str(args[0]), "item": args[1]}])
            return _Rows()
        if q.startswith("SELECT draft_moved("):
            self.writes.append(["moved", {"encounter_id": str(args[0]), "versions": args[2]}])
            return _Rows()
        if q.startswith("INSERT INTO "):
            return _Rows([self._insert(q, args)])
        if q.startswith("UPDATE "):
            return _Rows(self._update(q, args))
        for pattern, rows in (                     # rows as functions: a call without a visit (prices) asks only for what it has
                (r"SELECT e\.\*, .* FROM encounters e JOIN patients p", lambda: [v["other"]["encounter"] if self._other(args) else v["encounter"]]),
                (r"SELECT 1 FROM encounters WHERE encounter_id = %s FOR UPDATE", lambda: [{}]),
                (r"SELECT status FROM encounters", lambda: [v["encounter"]]),
                (r"SELECT \* FROM clinical_findings ", lambda: [v["findings"]] if v.get("findings") else []),
                (r"SELECT (va_sc_od, [\w, ]*) FROM clinical_findings ", lambda: [{k: v["findings"].get(k) for k in q[7:].partition(" FROM")[0].split(", ")}] if v.get("findings") else []),
                (r"SELECT \* FROM medications .* ORDER BY encounter_id IS NOT NULL", lambda: sorted(v["medications"], key=lambda m: m["encounter_id"] is not None)),
                (r"SELECT \* FROM (allergies|medications|problems) ", lambda: v[m[1]]),
                (r"SELECT status, due_on, detail FROM tasks ", lambda: [t for t in v["tasks"] if t["kind"] == "rx" and t["encounter_id"] == args[1] and t["title"] in args[2]]),
                (r"SELECT 1 FROM tasks .* strpos", lambda: [t for t in v["tasks"] if t["kind"] == "rx" and t["title"] == args[1] and args[2] in (t["detail"] or "")
                                                             and t["created_at"] > dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=90)]),
                (r"SELECT version, transcript, content, created_at FROM notes .* kind = 'ai_draft'", lambda: [x for x in [v["other"]["ai_draft"] if self._other(args) else ai] if x]),
                (r"SELECT version, transcript FROM notes .* kind = 'ai_draft' ORDER BY version", lambda: v["drafts"]),
                (r"SELECT transcript, content, created_at FROM notes .* kind = 'ai_draft'", lambda: [ai] if ai else []),
                (r"SELECT coalesce\(max\(version\), 0\) \+ 1 AS v FROM notes", lambda: [{"v": v["last_version"] + 1}]),
                (r"SELECT \* FROM physician_drafts .* request_id = ", lambda: [wd] if wd and str(wd["request_id"]) == str(args[-1]) else []),
                (r"SELECT .* FROM physician_drafts .* ORDER BY revision DESC LIMIT 1", lambda: [wd] if wd else []),
                (r"SELECT coalesce\(max\(revision\), 0\) \+ 1 AS r FROM physician_drafts", lambda: [{"r": max(v.get("last_revision", 0), wd["revision"] if wd else 0) + 1}]),
                (r"SELECT coalesce\(max\(revision\), 0\) AS r FROM physician_drafts d", lambda: [{"r": args[1] - 1 if args[1] - 1 > v.get("moved_revision", 0) else 0}]),
                (r"SELECT full_name FROM users", lambda: [{"full_name": "Dr. Demo Provider"}]),
                (r"SELECT item FROM assistant_kept", lambda: [{"item": i} for i in v["seen"] if i in args[1]]),
                (r"SELECT 1 FROM ambient_sessions ", list),                 # no recorded conversations
                (r"SELECT e\.encounter_id, e\.patient_id, e\.status, e\.chief_complaint, e\.created_at", lambda: v["visits"]),      # wrong_chart.where_to: the physician's others of today
                (r"SELECT table_name, record_id FROM audit_logs", lambda: v["mine"]),
                (r"SELECT p.patient_id, p.first_name, p.last_name FROM encounters e", lambda: [{k: v["other"]["encounter"][k] for k in ("patient_id", "first_name", "last_name")}] if self._other(args) else []),
                (r"SELECT (DISTINCT ON \(\w+\) )?(r\.)?\w+ AS id, ", lambda: [dict(x) for x in v["done_here"].get(re.search(r" FROM (\w+)", q)[1], ())]),      # wrong_chart._entered, by table; no scans and no target pressures in the demo
                (r"SELECT pgp_sym_decrypt", lambda: [{"w": args[0]}]),
                (r"SELECT .* FROM chart_joins ", list),                      # one patient, one chart
                (r"SELECT first_name, last_name, dob, corrected_at FROM patient_corrections", lambda: v["corrections"]),
                (r"SELECT first_name, last_name, dob FROM patients", lambda: [v["patient"]]),
                (r"SELECT sex FROM patients", lambda: [v["patient"]]),
                (r"SELECT 1 FROM patients .* FOR NO KEY UPDATE", lambda: [{}]),
                (r"SELECT recall_id FROM recalls .* status = 'closed'", lambda: [r for r in v["recalls"] if r["status"] == "closed" and r["recall_id"] in args[-1]] if args else []),
                (r"SELECT 1 FROM imaging_(instances|studies) ", list),       # no scans in the demo
                (r"SELECT .* FROM spoken_words ", lambda: [w for w in [v.get("words", {}).get(str(args[0]))] if w]),      # words in no note yet: lib/demo.ts keeps them itself, and shows them only to a move
                (r"SELECT .* FROM clinic_prices ", list)):                   # nor prices of its own
            if m := re.match(pattern, q):
                return _Rows(rows())
        if "chart" in v and (rows := self._chart(q, args)) is not None:
            return _Rows(rows)
        self.unknown = LookupError(f"the demo's database does not know: {q[:160]}")      # the assistant answers "nothing" to a fault of its own: call() still hears of this one
        raise self.unknown

    def _other(self, args):
        """A query about the visit the words are moved to."""
        return "other" in self.v and str(args[0]) == self.v["other"]["encounter"]["encounter_id"]

    def transaction(self):
        return contextlib.nullcontext()

    def _chart(self, q, args):
        """What the visit assistant asks (listen.py, recap.py): the earlier visits and everything that ever stood on this patient's chart. A row's `recorded_day` is the clinic's day of `recorded_at`."""
        c, visit, today = self.v["chart"], self.v["encounter"], self.v["today"]
        now, seen = visit["encounter_id"], {x["encounter_id"]: x for x in c["encounters"]}
        of = lambda eid: {**COLUMNS, **(c["findings"].get(eid) or {})}      # noqa: E731
        notes = lambda eid, *kinds: [n for n in c["notes"] if n["encounter_id"] == eid and n["kind"] in kinds]      # noqa: E731
        before = sorted((x for x in c["encounters"] if x["encounter_id"] != now and x["status"] in ("signed", "billed") and x["date_of_service"] <= visit["date_of_service"]), key=lambda x: (x["date_of_service"], x["signed_at"]), reverse=True)
        given = [t for t in c["treatments"] if not t["removed_at"]]

        def added(rows, name):                     # recap._ADDED: put on a list since the last visit, and not by it
            return sorted(({**x, "name": x[name], "eye": x.get("eye"), "day": x["recorded_day"]} for x in rows if x["recorded_at"] > args["signed"] or x["recorded_day"] > args["day"]), key=lambda x: x["recorded_at"], reverse=True)

        def since(rows, key):                      # watching.of: a line that replaced another one goes on from it
            def first(x):
                return min([x["recorded_day"], *(first(y) for y in rows if y["replaced_by"] and str(y["replaced_by"]) == str(x[key]))])
            return [{**x, "since": first(x)} for x in rows if x["status"] == "active"]

        def listed():                              # pressure_change._MEDS, for a visit that is still open
            day = lambda eid, other: seen[eid]["date_of_service"] if eid in seen else other      # noqa: E731
            rows = [{**m, "since": day(m["encounter_id"], m["recorded_day"]), "until": day(m["stopped_encounter"], m["stopped_day"]) if m["status"] == "stopped" and m["stopped_encounter"] != now else None}
                    for m in c["medications"] if not m["mistake"] and m["encounter_id"] != now]
            return sorted(({**m, "until": m["until"] if m["until"] and m["until"] <= args["day"] else None} for m in rows if m["since"] <= args["day"]), key=lambda m: (m["since"], m["recorded_at"]))

        def ahead():                               # before_leaving.lines: a return that is due or booked, except the one this visit came from
            here = {str(a.get("recall_id")) for a in c["appointments"] if a["encounter_id"] == now and a["status"] == "checked-in"}
            return any(r["status"] in ("due", "scheduled") and str(r["recall_id"]) not in here for r in c["recalls"]) or any(a["status"] == "scheduled" and a["starts_day"] >= visit["date_of_service"] for a in c["appointments"])

        for pattern, rows in (
                (r"SELECT 1 FROM encounters WHERE patient_id = %s AND encounter_id <> %s AND status IN", lambda: [x for x in c["encounters"] if x["encounter_id"] != now and x["status"] in ("queued", "in-progress") and args[3] <= x["date_of_service"] <= args[2]]),
                (r"SELECT encounter_id, date_of_service, created_at, signed_at FROM encounters", lambda: before[:1]),
                (r"SELECT e\.encounter_id, e\.date_of_service, f\.lids_od", lambda: [{**of(x["encounter_id"]), **x} for x in before][:args[-1]]),
                (r"SELECT e\.encounter_id, e\.date_of_service, f\.iop_od, f\.iop_os, EXISTS", lambda: [{**of(x["encounter_id"]), **x, "amended": any("glasses" not in n["content"] for n in notes(x["encounter_id"], "amendment"))} for x in before][:30]),
                (r"SELECT iop_od, iop_os FROM clinical_findings", lambda: [of(now)]),
                (r"SELECT f\.\*, v\.encounter_id, v\.date_of_service AS on", lambda: [{**of(x["encounter_id"]), **x, "on": x["date_of_service"], "words": "\n".join(n["transcript"] or "" for n in notes(x["encounter_id"], "ai_draft")) if x["status"] not in ("signed", "billed") else None}
                                                                                     for x in sorted(c["encounters"], key=lambda x: x["date_of_service"], reverse=True) if x["status"] != "cancelled"]),
                (r"SELECT e\.encounter_id, e\.chief_complaint, EXISTS .* patient_calls", lambda: [] if notes(now, "ai_draft") else [      # urgent._WORDS without calls: the demo takes none
                    {"encounter_id": now, "chief_complaint": visit["chief_complaint"], "call_id": None, "treated": any(0 <= (visit["date_of_service"] - t["done_on"]).days <= args["lately"] for t in given)}]),
                (r"SELECT .* FROM patient_calls ", list),
                (r"SELECT .* FROM imaging_studies ", list),      # no scans
                (r"SELECT .* FROM iop_targets ", list),          # and no target pressures in the demo
                (r"SELECT note_id, encounter_id, kind, content FROM notes", lambda: [n for n in c["notes"] if n["encounter_id"] in args[0] and n["kind"] != "ai_draft"]),
                (r"SELECT n\.note_id, n\.encounter_id, n\.kind, n\.content, n\.transcript", lambda: [{**n, "written": n["created_day"], "on": x["date_of_service"]} for x in before for n in notes(x["encounter_id"], "signed", "amendment")]),
                (r"SELECT c\.claim_id, c\.encounter_id, c\.cpt_codes FROM billing_claims", lambda: [x for x in c["claims"] if not x.get("superseded_at")]),
                (r"SELECT treatment_id, code, name, eye, drug, done_on FROM treatments", lambda: sorted(given, key=lambda t: (t["done_on"], str(t["treatment_id"])))),
                (r"SELECT treatment_id, name, note, coalesce\(done_on", lambda: [{**t, "on": t["done_on"] or t["recorded_day"]} for t in given]),
                (r"SELECT \* FROM treatments ", lambda: sorted((t for t in given if t["eye"] in (args[1], "NA") and t["encounter_id"] != now and min(args[2], args[3] - dt.timedelta(days=args[4])) <= t["done_on"] <= args[5]), key=lambda t: t["done_on"])),
                (r"SELECT problem_id, code, description, eye, recorded_at::date AS on FROM problems", lambda: sorted(({**p, "on": p["recorded_day"]} for p in sorted(c["problems"], key=lambda p: str(p["problem_id"])) if p["status"] != "mistake"), key=lambda p: p["recorded_at"], reverse=True)),
                (r"SELECT code FROM problems", lambda: [p for p in c["problems"] if p["status"] == "active" and p["code"]]),
                (r"WITH RECURSIVE c AS .* FROM medications ", lambda: since(c["medications"], "med_id")),
                (r"WITH RECURSIVE c AS .* FROM problems ", lambda: since(c["problems"], "problem_id")),
                (r"SELECT x\.allergy_id", lambda: added(c["allergies"], "substance")),
                (r"SELECT x\.problem_id", lambda: added([p for p in c["problems"] if p["status"] == "active" and not p["encounter_id"]], "description")),
                (r"SELECT x\.med_id", lambda: added([m for m in c["medications"] if m["status"] == "active" and not m["encounter_id"]], "name")),
                (r"SELECT med_id, name, eye, stopped_reason, stopped_at::date AS on FROM medications", lambda: sorted(({**m, "on": m["stopped_day"]} for m in c["medications"] if m["status"] == "stopped" and not m["mistake"] and m["stopped_reason"] and m["stopped_encounter"] != now), key=lambda m: m["stopped_at"], reverse=True)),
                (r"SELECT m\.\*, coalesce\(v\.date_of_service", listed),
                (r"SELECT appointment_id, starts_at::date AS day, status FROM appointments", lambda: sorted(({**a, "day": a["starts_day"]} for a in c["appointments"] if a["status"] in ("no-show", "left") and args[1] < a["starts_day"] < args[2]), key=lambda a: a["starts_at"])),
                (r"SELECT appointment_id, reason, starts_at::date AS on FROM appointments", lambda: [{**a, "on": a["starts_day"]} for a in c["appointments"] if a["reason"] and a["status"] in ("scheduled", "checked-in")]),
                (r"SELECT EXISTS \(SELECT 1 FROM recalls", lambda: [{"yes": ahead()}]),
                (r"SELECT task_id, title, detail, resolution, status", lambda: [{**t, "done": t["done_day"], "made": t["created_day"]} for t in c["tasks"]])):
            if re.match(pattern, q):
                return rows()

    def _own_plans(self, q, args):
        """The doctor's own plans (own_plan_routes.py)."""
        here = [p for p in self.v["own_plans"] if not p["gone_at"]]
        if q.startswith("SELECT plan_id, name, rows, created_at FROM own_plans WHERE gone_at IS NULL AND"):
            return sorted((p for p in here if args["p"] is None or str(p["plan_id"]) == str(args["p"])), key=lambda p: p["name"].lower())
        if q.startswith("INSERT INTO own_plans (name, rows)"):
            row = {"plan_id": uuid.uuid4(), "name": args[0], "rows": args[1], "created_at": self.moment, "gone_at": None}
            self.v["own_plans"].append(row)
        elif m := re.fullmatch(r"UPDATE own_plans SET (gone_at = now\(\)|name = %s) WHERE plan_id = %s(?: RETURNING plan_id, name)?", q):
            row = next(p for p in here if str(p["plan_id"]) == str(args[-1]))
            row |= {"gone_at": self.moment} if "now()" in m[1] else {"name": args[0]}
        else:
            raise LookupError(f"the demo's database does not know: {q[:160]}")
        self.writes.append(["own_plans", row])
        return [{k: row[k] for k in ("plan_id", "name")}]

    def _refills(self, q, args):
        """The tasks about refills (med_list.py): ordered at a visit, stopped since, what the pharmacy and the patient must hear. No calls in the demo."""
        rx = sorted((t for t in self.v.get("tasks", ()) if t["kind"] == "rx"), key=lambda t: (t["created_at"], t["title"]))
        mine, off = [t for t in rx if t["title"].startswith("Refill")], med_list.AT_PHARMACY
        lately = lambda t, days: (t["done_at"] or dt.datetime.now(dt.timezone.utc)) > dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)      # noqa: E731
        closed = {"status": "cancelled", "done_at": dt.datetime.now(dt.timezone.utc)}

        def news(row):                             # the one task of the front desk; the patient's number stands on the chart
            return self.task(patient_id=row["p"], title=row["t"], kind="call", role="frontdesk", due_on=self.v["today"], urgent=row["u"], detail=f"{row['d']}\nNumber: {self.v['patient'].get('phone') or 'none on the chart'}", news=row["n"])

        for pattern, run in (
                (r"UPDATE tasks SET detail = concat\(detail, %s::text\), due_on .* \(refill_of = %s OR lower\(title\) = lower\(%s\)\)", lambda: self.change([t for t in mine if t["status"] == "open" and (t["refill_of"] == args[2] or t["title"].lower() == args[3].lower()) and not t["refill_off"]], lambda t: {"detail": (t["detail"] or "") + args[0], "due_on": t["due_on"] and min(t["due_on"], self.v["today"])})),
                (r"SELECT to_char\(created_at, 'FMMon FMDD'\) AS day, due_on FROM tasks", lambda: [{"day": f"{t['created_at']:%b} {t['created_at'].day}", "due_on": t.get("due_on")} for t in rx if t["status"] == "open" and t["title"].lower() in [x.lower() for x in args[1:3]]][:1]),
                (r"UPDATE tasks SET refill_of = %s WHERE task_id", lambda: self.change([t for t in rx if t["task_id"] == args[1]], {"refill_of": args[0]})),
                (r"UPDATE tasks SET refill_of = %s WHERE refill_of", lambda: self.change([t for t in rx if t["refill_of"] == args[1]], {"refill_of": args[0]})),
                (r"SELECT title FROM tasks WHERE patient_id = %s AND cancel_at_pharmacy", lambda: [t for t in rx if t["cancel_at_pharmacy"]]),
                (r"SELECT task_id, title FROM tasks WHERE patient_id = %s AND cancel_at_pharmacy", lambda: [t for t in rx if t["cancel_at_pharmacy"]]),
                (r"SELECT \* FROM tasks .* starts_with\(title, 'Refill'\) AND \(refill_of = %s OR title", lambda: [t for t in mine if (t["refill_of"] == args[1] or t["title"] == args[2]) and (t["status"] == "open" or t["status"] == "done" and not t["refill_off"] and lately(t, 90))]),
                (r"UPDATE tasks SET refill_off = %s, cancel_at_pharmacy = %s WHERE task_id = ANY", lambda: self.change([t for t in rx if t["task_id"] in args[2]], {"refill_off": args[0], "cancel_at_pharmacy": args[1]})),
                (r"UPDATE tasks SET refill_off = %s, cancel_at_pharmacy = cancel_at_pharmacy OR", lambda: self.change([t for t in rx if t["refill_of"] and t["refill_off"] in args[3]], lambda t: {"refill_off": args[0], "cancel_at_pharmacy": t["cancel_at_pharmacy"] or t["refill_off"].startswith(off)})),
                (r"UPDATE tasks SET status = 'cancelled', .* refill_off = %s, cancel_at_pharmacy = due_on IS NOT NULL", lambda: self.change([t for t in rx if t["task_id"] == args[3]], lambda t: {**closed, "done_by": args[0], "resolution": args[1], "refill_off": args[2], "cancel_at_pharmacy": bool(t["due_on"])})),
                (r"UPDATE tasks SET cancel_at_pharmacy = false WHERE task_id = ANY", lambda: self.change([t for t in rx if t["task_id"] in args[0]], {"cancel_at_pharmacy": False})),
                (r"UPDATE tasks SET status = 'cancelled', done_at = now\(\), done_by = %s, resolution = 'the refills have changed'", lambda: self.change([t for t in self.v["tasks"] if t["task_id"] in args[1]], {**closed, "done_by": args[0], "resolution": "the refills have changed"})),
                (r"SELECT task_id, news, title, detail FROM tasks", lambda: [t for t in self.v["tasks"] if t["news"] and t["status"] == "open"]),
                (r"SELECT news FROM tasks WHERE status = 'done'", lambda: sorted((t for t in self.v["tasks"] if t["news"] and t["status"] == "done" and set(args[0]) & t["news"].keys()), key=lambda t: t["done_at"])),
                (r"SELECT task_id, call_id, title, status, refill_off", lambda: [{**t, "day": f"{t['created_at']:%b} {t['created_at'].day}"} for t in mine if t["refill_of"] and (lately(t, 14) or t["task_id"] in args[1])]),
                (r"SELECT \*, to_char\(created_at, 'FMMon FMDD, FMHH12:MI AM'\) AS day FROM tasks", lambda: [{**t, "day": f"{t['created_at']:%b} {t['created_at'].day}, {t['created_at'].hour % 12 or 12}:{t['created_at']:%M %p}"} for t in mine if t["refill_of"] and (
                    t["cancel_at_pharmacy"] or t["status"] in ("open", "done") and (not t["refill_off"] or t["refill_off"].startswith(off)) and lately(t, 90))]),
                (r"SELECT \* FROM tasks .* status = 'open' AND starts_with\(title, %s\)", lambda: [t for t in rx if t["status"] == "open" and t["title"].startswith(args[1])]),
                (r"INSERT INTO tasks .* 'rx', %s, %s, 'technician'", lambda: [self.task(kind="rx", role="technician", **dict(zip(("patient_id", "title", "eye", "detail", "call_id", "refill_of"), args)))]),
                (r"INSERT INTO tasks .* 'call', ", lambda: [news(args)])):
            if re.match(pattern, q):
                return run()
        return None

    def task(self, **row):
        """A task made here and stored by lib/demo.ts as it stands."""
        row = {**TASK, "task_id": str(uuid.uuid4()), "status": "open", "created_at": self.moment, **row}
        self.v["tasks"] = [*self.v["tasks"], row]
        self.writes.append(["tasks", row])
        return row

    def change(self, tasks, new):
        for t in tasks:
            what = new(t) if callable(new) else new
            t |= what
            self.writes.append(["tasks", {"task_id": t["task_id"], **what}])
        return tasks

    def _insert(self, q, args):
        table, cols, values = re.match(r"INSERT INTO (\w+) \((.*?)\) VALUES \((.*)\)(?: RETURNING .*)?$", q).groups()
        ids = {"notes": "note_id", "physician_drafts": "draft_id", "medications": "med_id"}
        if table not in ids:
            raise LookupError(f"the demo's database does not store: {table}")
        left = iter(args)
        fixed = {"current_clinic()": None, "gen_random_uuid()": uuid.uuid4(), "'ai_draft'": "ai_draft"}
        row = {c: next(left) if x == "%s" else fixed[x] for c, x in zip(cols.split(", "), values.split(", "), strict=True)}
        row |= {"created_at": dt.datetime.now(dt.timezone.utc), ids[table]: uuid.uuid4()} | ({"status": "active", **USE} if table == "medications" else {})
        self.writes.append([table, row])
        if table == "medications":
            self.v["medications"] = [*self.v["medications"], row]
        return row

    def _update(self, q, args):
        """med_list.stop(): a line leaves the list; its prescription nobody has called in is not needed any more, one on hold says so."""
        v = self.v
        if q.startswith("UPDATE medications SET status = 'stopped'"):
            by, why, visit, new, mistake, med = args
            rows = [m for m in v["medications"] if m["med_id"] == med]
            v["medications"] = [m for m in v["medications"] if m["med_id"] != med]
            table, change = "medications", {"status": "stopped", "stopped_at": dt.datetime.now(dt.timezone.utc), "stopped_by": by, "stopped_reason": why, "stopped_encounter": visit, "replaced_by": new, "mistake": mistake}
        elif q.startswith("UPDATE medications SET encounter_id = %s, source = %s, erx_status = %s, name = %s, sig = %s WHERE med_id"):      # the same line listed twice: the other one takes the prescription
            *new, med = args
            table, rows, change = "medications", [m for m in v["medications"] if m["med_id"] == med], dict(zip(("encounter_id", "source", "erx_status", "name", "sig"), new))
        elif re.match(r"UPDATE tasks SET (status = 'cancelled'|detail = concat_ws).* WHERE patient_id = %s AND encounter_id = %s AND kind = 'rx' AND status = 'open' AND title = ANY", q):
            *said, _, visit, titles = args
            rows = [t for t in v["tasks"] if t["kind"] == "rx" and t["status"] == "open" and t["encounter_id"] == visit and t["title"] in titles and (len(said) == 1) == bool(t["due_on"])]
            v["tasks"] = [t for t in v["tasks"] if t not in rows]
            table, change = "tasks", None if len(said) == 1 else {"status": "cancelled", "done_at": dt.datetime.now(dt.timezone.utc), "done_by": said[0], "resolution": said[1]}
        else:
            raise LookupError(f"the demo's database does not change: {q[:160]}")
        rows = [{**r, **(change or {"detail": f"{r['detail'] or ''}\n{v['today']} NO LONGER WANTED ({args[0]}): do not send it; if the pharmacy has it, cancel it there.".strip()})} for r in rows]
        self.writes += [[table, r] for r in rows]
        return rows


def _typed(x, key=""):
    """JSON knows no dates and no ids; the rows of a database do."""
    if isinstance(x, dict):
        return {k: v if k in ("content", "review_decisions") else _typed(v, k) for k, v in x.items()}
    if isinstance(x, list):
        return [_typed(v, key) for v in x]
    if isinstance(x, str):
        if key.endswith("_at"):
            return dt.datetime.fromisoformat(x)
        if key in ("today", "dob", "date_of_service") or key.endswith(("_on", "_day")):
            return dt.date.fromisoformat(x)
        if key in ("med_id", "recall_id", "refill_of"):
            return uuid.UUID(x)
    return x


# Every name a patient had is masked, as deid.NAMES does it in SQL. No log of who looked, no scans, no letters and no glasses prescription: the demo says so.
audit.read = lambda conn, table, rows, key: rows
imaging.sweep = lambda conn: None
letters.wanted = lambda *a: []
papers.wanted = lambda *a: []
main._glasses = lambda *a: None
unchanged.history = lambda conn, e, audit: (conn.v["exams"], conn.v["given"], {str(x["on"]) for x in conn.v["exams"]})      # the earlier signed visits, as lib/demo.ts keeps them
same_again.last_visit = lambda conn, e, audit: next((same_again.visit(x["on"], x["provider"], True, x["note"] or {}, x["amended"]) for x in conn.v["exams"]), None)
same_again.ordered = lambda conn, pid: same_again.by_line({**t, "day": f"{t['created_at']:%b} {t['created_at'].day}"} for t in conn.v["tasks"] if t["status"] == "open" and t["kind"] == "rx" and not t["refill_off"] and (t["refill_of"] and t["title"].startswith("Refill") or t["title"].startswith("Prescription not sent")))
# the notes for the next visit, kept by lib/demo.ts; here: said at this visit, counts: open, or ticked off while a visit was open that still is
told_meds_routes.unchecked = lambda conn, pid: told_meds.unchecked(sorted((t for t in conn.v.get("tasks") or () if t["title"] in (told_meds.TASK, told_meds.NOT_DONE)), key=lambda t: t["created_at"]))
next_time.spoken = lambda conn, pid, said_at=None: [_masked(conn, n["words"]) for n in conn.v.get("next_time") or () if n["here" if said_at else "counts"]]
join_charts.mixed_up = lambda *a: None                    # one patient, one chart
join_charts.others = lambda *a: []
db.today = lambda conn: conn.v["today"]


def _put_words(conn, visit, words, version):
    """spoken_words.put: lib/demo.ts stores them."""
    row = conn.v["words"][str(visit)] = {"revision": conn.v["words"][str(visit)]["revision"] + 1, "draft_version": version if words else 0, "saved_at": conn.moment, "locked": words or None}
    conn.writes.append(["spoken_words", {"encounter_id": str(visit), "words": words, "draft_version": row["draft_version"]}])


spoken_words.put, spoken_words._key = _put_words, lambda: ""


def _put_away(conn, visit, gone):
    """What was moved to another patient's visit, remembered by lib/demo.ts like the words."""
    conn.v.setdefault("away", {})[str(visit)] = gone
    conn.writes.append(["away", {"encounter_id": str(visit), "away": gone}])


spoken_words.away, spoken_words.put_away = lambda conn, visit: conn.v.get("away", {}).get(str(visit)) or [], _put_away
assistant_kept.reminders = lambda conn, visit: conn.v.get("reminders") or []

# ---------- what lib/demo.ts may ask ----------


class _Response:
    def __init__(self):
        self.headers = {}


def _sign(conn, visit, body, user):
    """Everything /sign checks before it writes, by /sign itself; then what it worked out, for the demo to store."""
    try:
        main.sign(visit, body, None, user, conn)
    except Signable as reached:
        frame = reached.__traceback__
        while frame.tb_frame.f_code is not main.sign.__code__:
            frame = frame.tb_next
        x = frame.tb_frame.f_locals
    b, f, dos = body.billing, body.findings, x["dos"]
    label = med_list.label
    ai = x["ai"].billing
    tasks, pid = [], x["pid"]
    med_list.apply(conn, user, pid, visit, x["med_plan"], x["stopped"], lambda line: main._send_rx(user, line), lambda *t: tasks.append(t))
    refill = lambda kind, title, eye, role, detail: conn.task(patient_id=pid, encounter_id=visit, kind=kind, title=title, eye=eye, role=role, detail=detail)["task_id"]      # noqa: E731
    med_list.refill(conn, user, x["e"], "Dr. Demo Provider", x["refills"], same_again.words_for_refills(x["masked"], f), x["despite"], lambda line: main._send_rx(user, line), refill)
    problems, confirmed, on_list = [], [], x["lists"]["problems"]           # as main.sign does with each diagnosis
    for d in b.icd10_codes:
        add, old = problem_list.step(on_list, d.code, d.eye)
        if not add and (known := problem_list.confirms(on_list, d.code, d.eye)):
            confirmed.append(known["problem_id"])
        if add:
            old = [p for p in old if p in x["lists"]["problems"]]
            problems.append({"code": d.code, "description": d.description, "eye": d.eye, "replaces": [p["problem_id"] for p in old], "ended_reason": f"signed as {d.code} on {dos}"})
            on_list = [p for p in on_list if p not in old] + [{**problems[-1], "status": "active", "problem_id": None}]
    used = main.used_as_written(x["active"], body.medications, x["refills"])
    for m in conn.v["medications"]:
        m |= USE if m["med_id"] in used else {}
    changed = signing.list_diff([ai.visit_code, *ai.procedures, *ai.diagnostics], [b.visit_code, *b.procedures, *b.diagnostics], lambda c: c.code)
    return {"fulfilled": x["fulfilled"], "told": x["pressed"], "acknowledged": list(x["rv"]["accepted"]), "overridden": [why for item, why in x["stop_acked"].items() if ":given:" not in item], "corrections": x["r"]["corrections"], "unchanged": x["rv"]["unchanged"],
            "tasks": tasks, "problems": problems, "confirmed": confirmed, "met": _met(conn, {**x["lists"], "problems": on_list}),
            "taken": _taken(told_meds_routes.open_lines(conn, x["e"], x["active"], main.told_mod.said(x["masked"], x["pressed"]), main._plan_words(f), [m.name for m in body.medications], main.gone_at_signing(x["stopped"], x["med_plan"]), main.asked_at_signing(x["asked_meds"])), body.meds_left),
            "used": used,
            "unanswered": [{"label": label(q["row"]), "eye": q["row"]["eye"], "why": q["why"]} for q in x["unanswered"]], "unclear": x["unclear"],
            "reminders": said_risks.reminders(*said_risks.not_on_chart({**x["lists"], "problems": on_list}, x["masked"])),
            "orders": [{**o.model_dump(), "due": main.order_due(o.title, f.plan_text, dos), "names_a_time": bool(main._NAMES_A_TIME.search(o.title)), "errand": main.plan_lines.errand(o.title)} for o in body.orders],
            "returns": [dos + dt.timedelta(days=n) for n in main.return_days(body.follow_up, f.plan_text)],
            "claim_reasons": [*b.ncci_flags, *scribe.claim_warnings(b, dos), *scribe.postop_warning(b, f.assessment_text),
                              *([f"codes changed at signing from the reviewed draft (added {', '.join(changed['added']) or 'none'}; removed {', '.join(changed['removed']) or 'none'}): ask the physician if they look wrong"]
                                if any(changed.values()) else [])],
            "total_charges": scribe.total_charges(b, charges.prices(conn, dos)), "billing": b, "coding_version": coding.label(coding.resource(dos))}


def _taken(rows, left):
    return told_meds_routes.what_was_said([r for r in rows if r["id"] not in left])


def _stop(conn, visit, body, user):
    """A line of a signed visit, taken off on the chart: its prescription, and what the pharmacy must hear."""
    tasks = []
    med_list.tell_pharmacy(med_list.stop(conn, user, conn.v["medications"][0]["med_id"], body.get("reason")), lambda *t: tasks.append(t))
    return tasks


def _refill_closed(conn, visit, body, user):
    """The staff closed a task about a refill: main.task_done."""
    t = next(t for t in conn.v["tasks"] if t["task_id"] == body["task_id"])
    if t["title"].startswith(med_list.NOT_WANTED):
        med_list.pharmacy_heard(conn, t)
    if t["title"].startswith("Refill") and t["status"] == "cancelled":
        conn.change([t], {"refill_off": calls.NOT_ORDERED})
        med_list.refill_news(conn, user, t["patient_id"])


def _masked(conn, words):
    p = conn.v.get("encounter") or conn.v["patient"]
    return main.deid.mask(words, p["first_name"], p["last_name"], conn.v["patient"]["dob"])


def _met(conn, lists):
    """main._reminders_met: the open reminders to record something that is on the chart now."""
    return [t["task_id"] for t in conn.v["tasks"] if t["status"] == "open" and t["role"] == "technician" and t["kind"] == "clinical" and said_risks.recorded(t["title"], lists)] + told_meds_routes.met([t for t in conn.v["tasks"] if t["kind"] == "clinical"], conn.v["medications"])


def _codes(conn, visit, body, user):
    """The services of the loaded code set with their sample prices; with a bill, also what is wrong with it."""
    fees = charges.prices(conn, conn.v["today"])
    out = {"prices": fees, "names": {x["code"]: x["description"] for xs in diagnosis_search.billing_codes().values() for x in xs}}
    if body:
        bill = scribe.Billing(**body)
        lines = [bill.visit_code, *bill.procedures, *bill.diagnostics]
        out |= {"problems": scribe.check(bill, conn.v["today"]) + [f"{c.code} is not in the demo code set" for c in lines if c.code not in fees], "total": scribe.total_charges(bill, fees)}
    return out


def _filled(conn, visit, body, user):
    """A drug recorded after the signature, against the chart: treatment_routes.fill_treatment."""
    return drug_check.filled_in(main.chart_lists(conn, body["patient_id"], active_only=True), main._latest_draft(conn, conn.v["encounter"])["transcript"], body, conn.v["today"])


def _alerts(conn, visit, body, user):
    """The warnings of the chart itself, as main.context() puts them together."""
    v = conn.v
    found = cds.alerts(v["allergies"], v["problems"], [], [r for r in v["recalls"] if r["status"] in ("due", "scheduled")], today=v["today"])
    return {"alerts": found + drug_check.on_the_list(v, v["encounter"]["dob"], v["encounter"]["date_of_service"]), "rules_version": cds.RULES_VERSION}


def _ask_all(conn, asked, u) -> dict:
    rows, day = conn.v["all"], dt.date.fromisoformat
    for name in ("iops", "seen", "visits", "ahead", "boxes", "billed"):
        rows[name] = [{**x, "on": day(x["on"])} for x in rows[name]]
    rows["iops"] = [{**x, "at": dt.datetime.fromisoformat(x["at"])} for x in rows["iops"]]
    rows["tasks"] = [{**x, "made": ask_all.ordered_on(day(x["made"]), x["detail"])} for x in rows["tasks"]]
    blank = {"kind": "boxes", "dilated": False, "boxes": None}
    rows["tests"] = [{**blank, "patient_id": x["patient_id"], "on": x["on"], "dilated": bool(x["findings"].get("dilation_time")), "boxes": [x["findings"].get(f"{b}_{s}") for b in ask_all.watching.BEHIND for s in ("od", "os")]} for x in rows.pop("boxes")]
    rows["tests"] += [{**blank, "patient_id": x["patient_id"], "on": x["on"], "kind": ask_all.watching.CODES[c[:5]]} for x in rows.pop("billed") for c in x["codes"] if c[:5] in ask_all.watching.CODES]
    out = ask_all.answer(asked, lambda name, **_: rows[name], u["sub"], db.today(conn))
    return {**out, "rows": [{k: v for k, v in r.items() if k != "read"} for r in out["rows"]]}


CALLS = {
    "process": (main.Dictation, lambda conn, e, b, u: main.process(e, b, False, u, conn)),
    "preview": (main.Dictation, lambda conn, e, b, u: main.process(e, b, True, u, conn)),
    "check-meds": (main.MedCheck, lambda conn, e, b, u: main.check_meds(e, b, u, conn)),
    "medication-list": (main.MedListIn, lambda conn, e, b, u: main.medication_list(e, b, u, conn)),
    "get-draft": (dict, lambda conn, e, b, u: physician_drafts.get_draft(e, _Response(), u, conn)),
    "put-draft": (physician_drafts.DraftSave, lambda conn, e, b, u: physician_drafts.put_draft(e, b, _Response(), u, conn)),
    "add-words": (additions.AddWords, lambda conn, e, b, u: additions.add_words(e, b, u, conn)),
    "sign": (main.SignIn, _sign),
    "alerts": (dict, _alerts),
    "listen": (listen.Heard, lambda conn, e, b, u: listen.listen(e, b, u, conn)),      # the visit assistant: today's words against the chart, and what is new since the last visit
    "correct": (corrections.Look, lambda conn, e, b, u: corrections.correct_the_note(e, b, u, conn)),      # one correction of the finished note, before and after
    "fact": (main.told_facts.Said, lambda conn, e, b, u: main.told_a_fact(e, b, u, conn)),      # a fact about the patient told to the assistant
    "said-meds": (told_meds_routes.SaidMeds, lambda conn, e, b, u: told_meds_routes.said_meds(e, b, u, conn)),      # what he really takes, against the list
    "told": (main.told_mod.Told, lambda conn, e, b, u: main.told_the_assistant(e, b, u, conn)),      # what a press on an instruction files
    "own-plans": (dict, lambda conn, e, b, u: own_plans.own_plans(u, conn)),
    "keep-plan": (own_plans.Note, lambda conn, e, b, u: own_plans.keep_plan(e, b, u, conn)),
    "save-plan": (own_plans.Save, lambda conn, e, b, u: own_plans.save_plan(b, u, conn)),
    "use-plan": (own_plans.Use, lambda conn, e, b, u: own_plans.use_plan(e, b, u, conn)),
    "rename-plan": (dict, lambda conn, e, b, u: own_plans.rename_plan(b["plan_id"], own_plans.Name(name=b["name"]), u, conn)),
    "remove-plan": (dict, lambda conn, e, b, u: own_plans.remove_plan(b["plan_id"], u, conn)),
    "recap": (dict, lambda conn, e, b, u: recap.recap(e, u, conn)),
    "ask-all": (ask_all.Ask, lambda conn, e, b, u: _ask_all(conn, b, u)),      # a question about all patients: the demo's rows instead of the database's
    "look-up": (look_up.AskHere, lambda conn, e, b, u: look_up.search(b.question, {"imaging": [], "calls": [], **conn.v["chart"], "me": conn.v["user"], "said": main.said_today(conn, {**conn.v["patient"], **conn.v["encounter"]}, b.transcript, b.told)}, db.today(conn))),      # a question in the doctor's own words; the demo has no scans and no calls
    "over-time": (dict, lambda conn, e, b, u: over_time.build(conn.v["chart"], db.today(conn))),
    "whose": (wrong_chart.Said, lambda conn, e, b, u: wrong_chart.whose(e, b, u, conn)),      # dictated into the wrong chart
    "move-words": (wrong_chart.Where, lambda conn, e, b, u: wrong_chart.where_to(e, b, u, conn)),
    "move": (wrong_chart.Move, lambda conn, e, b, u: wrong_chart.move(uuid.UUID(e), b, u, conn)),
    "moved-away": (wrong_chart.Said, lambda conn, e, b, u: bool(wrong_chart.moved_away(conn, e, b.text, b.known))),      # may these words be kept here again?
    "stop-med": (dict, _stop),
    "refill-closed": (dict, _refill_closed),
    "filled": (dict, _filled),
    "next-done": (dict, lambda conn, e, b, u: next_time.unrecorded({**main.chart_lists(conn, conn.v["encounter"]["patient_id"], active_only=True), "next_time": []}, _masked(conn, b["words"]))),      # Done on a note for the next visit
    "met": (dict, lambda conn, e, b, u: _met(conn, conn.v)),
    "codes": (dict, _codes),
    "glasses": (main.FindingsPut, lambda conn, e, b, u: b.model_dump(exclude_unset=True)),      # as the server writes them, or refuses them
    "diagnosis-codes": (diagnosis_search.Ask, lambda conn, e, b, u: diagnosis_search.diagnosis_codes(b)),
    "billing-codes": (dict, lambda conn, e, b, u: diagnosis_search.billing_codes()),
}


def call(name: str, visit: str, body: str) -> str:
    """{"answer", "rows"}: the route's own answer and what to store, or {"status", "detail"}: its refusal."""
    model, route = CALLS[name]
    conn = Db(_typed(json.loads(visit)))
    try:
        answer = route(conn, conn.v.get("encounter", {}).get("encounter_id"), model(**json.loads(body)), {"sub": conn.v["user"], "role": "provider"})
    except HTTPException as no:
        return json.dumps(_plain({"status": no.status_code, "detail": no.detail}))
    except ValidationError as no:              # what FastAPI answers to a body that does not fit
        return json.dumps(_plain({"status": 422, "detail": [{"loc": ["body", *e["loc"]], "msg": e["msg"], "type": e["type"]} for e in no.errors()]}))
    if conn.unknown:
        raise conn.unknown
    return json.dumps(_plain({"answer": answer, "rows": conn.writes}))
