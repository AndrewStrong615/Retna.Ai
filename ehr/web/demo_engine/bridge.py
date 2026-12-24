"""The public demo runs the server's own Python in the visitor's browser (Pyodide), so its note maker, its questions and its checks are the real ones.

Nothing of them is written a second time here. The real routes of backend/app are called as plain functions; this file only gives them what a server would:
- stand-ins for the packages a browser page does not need (FastAPI, PostgreSQL, sign-in);
- a database that knows ONE visit: lib/demo.ts (which keeps the made-up clinic in localStorage) sends that visit's rows along with every call, and gets
  back the answer and the rows to store. A question it does not know is an error, never a guess: then the server asks something new, and it belongs in Db.
"""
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


class _Finder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """The last one asked: whatever is no part of Python and is not packed with the demo becomes a stand-in."""
    def find_spec(self, name, path, target=None):
        top = name.partition(".")[0]
        if top != "app" and top not in sys.stdlib_module_names and not top.startswith("_"):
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
    return json.loads(json.dumps(x, default=lambda o: o.model_dump(mode="json") if hasattr(o, "model_dump") else str(o)))


def _stand_ins():
    sys.meta_path.append(_Finder())
    fastapi, encoders, jsonb = _Missing("fastapi"), types.ModuleType("fastapi.encoders"), types.ModuleType("psycopg.types.json")
    fastapi.HTTPException, fastapi.FastAPI, fastapi.APIRouter, fastapi.Depends = HTTPException, _Routes, _Routes, lambda *a, **k: None
    encoders.jsonable_encoder, jsonb.Jsonb = _plain, lambda x: x
    sys.modules.update({"fastapi": fastapi, "fastapi.encoders": encoders, "psycopg.types.json": jsonb})


_stand_ins()

from pydantic import ValidationError  # noqa: E402

from app import additions, audit, cds, charges, coding, db, diagnosis_search, imaging, letters, main, med_list, physician_drafts, said_risks, scribe, signing  # noqa: E402

# ---------- the database of one visit ----------


class _Rows(list):
    def fetchone(self):
        return self[0] if self else None

    def fetchall(self):
        return self


class Signable(Exception):
    """/sign reached its first write: nothing it checks is left."""


class Db:
    def __init__(self, visit: dict):
        self.v, self.writes = visit, []

    def execute(self, query, args=()):
        q = " ".join(query.split()) if isinstance(query, str) else ""
        v, ai, wd = self.v, self.v.get("ai_draft"), self.v.get("working")
        if not q:                                  # the only query that is put together from parts: the findings, when every check has passed
            raise Signable
        if q.startswith("INSERT INTO "):
            return _Rows([self._insert(q, args)])
        for pattern, rows in (
                (r"SELECT e\.\*, .* FROM encounters e JOIN patients p", [v["encounter"]]),
                (r"SELECT status FROM encounters", [v["encounter"]]),
                (r"SELECT \* FROM clinical_findings ", [v["findings"]] if v.get("findings") else []),
                (r"SELECT (va_sc_od, [\w, ]*) FROM clinical_findings ", [{k: v["findings"].get(k) for k in q[7:].partition(" FROM")[0].split(", ")}] if v.get("findings") else []),
                (r"SELECT \* FROM (allergies|medications|problems) ", None),
                (r"SELECT version, transcript, content, created_at FROM notes .* kind = 'ai_draft'", [ai] if ai else []),
                (r"SELECT transcript, content, created_at FROM notes .* kind = 'ai_draft'", [ai] if ai else []),
                (r"SELECT coalesce\(max\(version\), 0\) \+ 1 AS v FROM notes", [{"v": v["last_version"] + 1}]),
                (r"SELECT \* FROM physician_drafts .* request_id = ", [wd] if wd and str(wd["request_id"]) == str(args[-1]) else []),
                (r"SELECT .* FROM physician_drafts .* ORDER BY revision DESC LIMIT 1", [wd] if wd else []),
                (r"SELECT first_name, last_name, dob, corrected_at FROM patient_corrections", v["corrections"]),
                (r"SELECT first_name, last_name, dob FROM patients", [v["patient"]]),
                (r"SELECT 1 FROM patients .* FOR NO KEY UPDATE", [{}]),
                (r"SELECT recall_id FROM recalls .* status = 'closed'", [r for r in v["recalls"] if r["status"] == "closed" and r["recall_id"] in args[-1]] if args else []),
                (r"SELECT 1 FROM imaging_(instances|studies) ", []),       # no scans in the demo
                (r"SELECT .* FROM clinic_prices ", [])):                   # nor prices of its own
            if m := re.match(pattern, q):
                return _Rows(v[m[1]] if rows is None else rows)
        raise LookupError(f"the demo's database does not know: {q[:160]}")

    def _insert(self, q, args):
        table, cols, values = re.match(r"INSERT INTO (\w+) \((.*?)\) VALUES \((.*)\)(?: RETURNING .*)?$", q).groups()
        if table not in ("notes", "physician_drafts"):
            raise LookupError(f"the demo's database does not store: {table}")
        left = iter(args)
        fixed = {"current_clinic()": None, "gen_random_uuid()": uuid.uuid4(), "'ai_draft'": "ai_draft"}
        row = {c: next(left) if x == "%s" else fixed[x] for c, x in zip(cols.split(", "), values.split(", "), strict=True)}
        row |= {"created_at": dt.datetime.now(dt.timezone.utc), {"notes": "note_id", "physician_drafts": "draft_id"}[table]: uuid.uuid4()}
        self.writes.append([table, row])
        return row


def _typed(x, key=""):
    """JSON knows no dates and no ids; the rows of a database do."""
    if isinstance(x, dict):
        return {k: v if k in ("content", "review_decisions") else _typed(v, k) for k, v in x.items()}
    if isinstance(x, list):
        return [_typed(v, key) for v in x]
    if isinstance(x, str):
        if key.endswith("_at"):
            return dt.datetime.fromisoformat(x)
        if key in ("today", "dob", "date_of_service") or key.endswith("_on"):
            return dt.date.fromisoformat(x)
        if key in ("med_id", "recall_id"):
            return uuid.UUID(x)
    return x


# Every name a patient had is masked, as deid.NAMES does it in SQL. No log of who looked, no scans, and no letters: the demo says so.
audit.read = lambda conn, table, rows, key: rows
imaging.sweep = lambda conn: None
letters.wanted = lambda *a: []
db.today = lambda conn: conn.v["today"]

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
    changed = signing.list_diff([ai.visit_code, *ai.procedures, *ai.diagnostics], [b.visit_code, *b.procedures, *b.diagnostics], lambda c: c.code)
    return {"fulfilled": x["fulfilled"], "acknowledged": list(x["rv"]["accepted"]), "overridden": list(x["stop_acked"].values()), "corrections": x["r"]["corrections"],
            "medications": [{"line": c["line"], "replaces": c["old"] and c["old"]["med_id"]} for c in x["med_plan"]],
            "stopped": [{"med_id": m["med_id"], "eye": eye} for m, eye in x["stopped"]],
            "unanswered": [{"label": label(q["row"]), "eye": q["row"]["eye"], "why": q["why"]} for q in x["unanswered"]], "unclear": x["unclear"],
            "reminders": said_risks.reminders(*said_risks.not_on_chart(x["lists"], x["masked"])),
            "orders": [{**o.model_dump(), "due": main.order_due(o.title, f.plan_text, dos), "names_a_time": bool(main._NAMES_A_TIME.search(o.title))} for o in body.orders],
            "returns": [dos + dt.timedelta(days=n) for n in main.return_days(body.follow_up, f.plan_text)],
            "claim_reasons": [*b.ncci_flags, *scribe.claim_warnings(b, dos), *scribe.postop_warning(b, f.assessment_text),
                              *([f"codes changed at signing from the reviewed draft (added {', '.join(changed['added']) or 'none'}; removed {', '.join(changed['removed']) or 'none'}): ask the physician if they look wrong"]
                                if any(changed.values()) else [])],
            "total_charges": scribe.total_charges(b, charges.prices(conn, dos)), "billing": b, "coding_version": coding.label(coding.resource(dos))}


def _codes(conn, visit, body, user):
    """The services of the loaded code set with their sample prices; with a bill, also what is wrong with it."""
    fees = charges.prices(conn, conn.v["today"])
    out = {"prices": fees, "names": {x["code"]: x["description"] for xs in diagnosis_search.billing_codes().values() for x in xs}}
    if body:
        bill = scribe.Billing(**body)
        lines = [bill.visit_code, *bill.procedures, *bill.diagnostics]
        out |= {"problems": scribe.check(bill, conn.v["today"]) + [f"{c.code} is not in the demo code set" for c in lines if c.code not in fees], "total": scribe.total_charges(bill, fees)}
    return out


def _alerts(conn, visit, body, user):
    """The warnings of the chart itself, as main.context() puts them together."""
    v = conn.v
    found = cds.alerts(v["allergies"], v["problems"], [], [r for r in v["recalls"] if r["status"] in ("due", "scheduled")], today=v["today"])
    return {"alerts": found + cds.on_the_list(v["allergies"], v["problems"], v["medications"]), "rules_version": cds.RULES_VERSION}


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
    "codes": (dict, _codes),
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
    return json.dumps(_plain({"answer": answer, "rows": conn.writes}))
