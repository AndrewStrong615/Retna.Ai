"""Two papers that are no letters to doctors (migration 061, the words that ask for them: paper_words.py).

"Write a work note for two days", "do the prior auth for Eylea, right eye" ended as a bare task, and somebody wrote the paper by hand. Now signing writes it, the signing window has one line
for it, and the front desk gets one task to print it. This app sends nothing.

A note for work or school: the patient was here, the days and the limits the physician named, and nothing else. No diagnosis, drug or finding is ever read for it (`_work` takes nothing from the
chart but the name and the day). Days that nobody said are asked for, in the window or by the front desk; they are never guessed.

The facts for the insurer: the rows of the chart about one drug or treatment and one eye, each with its day, as they stood when the visit was signed. It argues nothing, and names what is not on
the chart. The staff copy the insurer's own form from it.
"""
import datetime as dt
import hashlib
import logging
import re
from typing import Literal
from uuid import UUID

from fastapi import Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, cds, coding, coverage, db, imaging, join_charts, letters, logsafe, may_have, paper_words, scribe_review as sr
from .main import FRONT, _task, app, conn_for

log = logging.getLogger("ehr.papers")
ASK = letters._ASK                                                   # "Ask the physician first: "
EYES = paper_words.EYES
KINDS = {"oct_macula": "OCT of the macula", "oct_nerve": "OCT of the optic nerve", "fundus_photo": "Photo of the retina", "visual_field": "Visual field test"}
ANSWER_DAYS = 14                                                     # then the front desk asks the insurer
BLOCKED = "This chart may hold two people: its lists have not been gone through since two charts were separated. No sheet can be made from it until that task is closed."

_named = lambda *names: frozenset().union(*(cds.NAMES[n] for n in names if n in cds.NAMES))                # noqa: E731
_RETINA = _named("anti vegf", "ozurdex", "iluvien", "yutiq", "triesence", "xipere", "susvimo", "syfovre", "izervay")
_PRESSURE = _named(*(d for _, members in may_have.KINDS for d in members)) | _named("durysta", "idose")
_DRY = _named("restasis", "xiidra", "miebo", "tyrvaya", "cequa", "vevye", "tryptyr")
PURPOSES = [("injections and implants for the retina", _RETINA), ("medicines that lower the pressure", _PRESSURE), ("medicines for dry eye", _DRY)]
_WHY = re.compile(r"\b(?:stop\w*|switch\w*|chang\w+|fail\w*|respon\w+|non-?respon\w+|inadequate\w*|insufficient\w*|suboptimal\w*|refractory|resistan\w+|persist\w+|despite|recur\w*|intoleran\w+|tolerat\w*|allerg\w+|react\w+|side effects?|burn\w*|sting\w*|instead|no longer|worse\w*|"
                  r"didn't|did not|without (?:effect|improvement)|not (?:working|effective|enough|controlled)|poor\w*|incomplete\w*|discontinu\w+)\b", re.I)


def _long(d) -> str:
    d = dt.date.fromisoformat(str(d)[:10])
    return f"{d:%A}, {d:%B} {d.day}, {d.year}"


def _short(d) -> str:
    d = dt.date.fromisoformat(str(d)[:10])
    return f"{d:%b} {d.day}, {d.year}"


def label(p) -> str:
    return f"Note for {p['whom']}" if p["kind"] == "work" else f"Facts for the insurer: {p['drug']}" + (f", {EYES[p['eye']]}" if p["eye"] in EYES else "")


def lines(p, name: str, visit) -> list[str]:
    """Every sentence of the note for work or school, but for its heading and the signature. It reads nothing but the days and limits of its own row."""
    out = [f"{name} was seen at this clinic on {_long(visit)}."]
    if p["days"] == "dates":
        a, b = p["starts"], p["ends"]
        out.append(f"Please excuse {name} from {p['whom']} " + (f"on {_long(a)}." if a == b else f"from {_long(a)} to {_long(b)}, both days included."))
    return out + ([f"Limits: {'; '.join(p['limits'])}."] if p["limits"] else [])


def _says(p) -> str | None:
    """What the signing window says about it, in one line."""
    if p["kind"] == "insurer":
        return None
    if not p["days"]:
        return None
    when = "Only that the patient was here" if p["days"] == "visit only" else f"Excused on {_long(p['starts'])}" if p["starts"] == p["ends"] else f"Excused from {_long(p['starts'])} to {_long(p['ends'])}, both days included"
    return when + "." + (f" {'; '.join(p['limits'])}." if p["limits"] else "")


def _key(p) -> str:
    """The paper and what it will say: another length than the one on the screen is another line."""
    what = [p[k] if k != "said" else None for k in ("kind", "whom", "days", "starts", "ends", "limits", "drug", "eye")]
    return f"{p['kind']}:{p['whom'] or p['drug'].lower()}:{hashlib.sha256(repr(what).encode()).hexdigest()[:8]}"


def wanted(conn, encounter, plan: str | None, follow_up: str | None, orders, draft) -> list[dict]:
    """The papers signing writes unless the physician takes them off. `need`: 'days' | 'eye' = nobody has said it. `why` 'dictation': only the dictation asks for it, the note does not."""
    day = encounter["date_of_service"]
    found = [{**p, "why": "note"} for p in paper_words.read("\n".join([plan or "", follow_up or "", *(o.title for o in orders)]), day)]
    same = lambda a, b: (a["kind"], a["whom"], (a["drug"] or "").lower()) == (b["kind"], b["whom"], (b["drug"] or "").lower())      # noqa: E731
    f = draft["content"].get("findings") or {}
    drafted = paper_words.read("\n".join([str(f.get("plan_text") or ""), str(draft["content"].get("follow_up") or ""), *(str(o.get("title") or "") for o in draft["content"].get("orders") or [])]), day)
    for p in paper_words.read(coverage.physician_words(draft["transcript"] or ""), day):
        # the physician took the words out of the note: only offered
        if not any(same(p, q) for q in found):
            found.append({**p, "said": None, "why": "dictation", "off": any(same(p, q) for q in drafted)})
    shared = any(p["kind"] == "insurer" for p in found) and join_charts.mixed_up(conn, encounter["patient_id"], "provider")
    out = []
    for p in found:
        need = "eye" if p["kind"] == "insurer" and not p["eye"] else "days" if p["kind"] == "work" and not (p["days"] and p["sure"]) else None
        row = {k: p[k] for k in ("kind", "whom", "days", "starts", "ends", "limits", "drug", "eye", "why")}
        out.append({**row, "key": _key(p), "label": label(p), "said": letters._words(p["said"])[:600] or None, "off": p.get("off", False), "need": need, "says": _says(p),
                    "blocked": BLOCKED if shared and p["kind"] == "insurer" else None})
    return out


def _filled(p: dict, days, starts, ends, eye, visit) -> dict:
    """The paper with what a person said about it."""
    p = dict(p)
    if days and p["kind"] == "work":
        if days == "dates" and not (starts and ends and starts <= ends and visit - dt.timedelta(days=14) <= starts and ends <= visit + dt.timedelta(days=paper_words.LAST)):
            raise HTTPException(422, f"write the first and the last day; the last one is at most {paper_words.LAST} days after the visit")
        if days == "visit only" and (starts or ends):
            raise HTTPException(422, "only the visit: no days")
        p |= {"days": days, "starts": starts, "ends": ends, "need": None}
    if eye and p["kind"] == "insurer":
        p |= {"eye": eye, "need": None}
    return p


def going(some: list[dict], seen: paper_words.Seen | None, visit) -> list[dict]:
    """What signing writes. 409 if the window showed other papers than the note asks for now. Without a window (`seen` None) what was asked for is written."""
    if seen is None:
        return [p for p in some if not p["off"]]
    if seen.shown != {p["key"] for p in some}:
        raise HTTPException(409, {"code": "medication_list_changed", "message": "The notes and papers for this visit changed while the signing window was open, so nothing was signed. Press Review & sign again."})
    on = {c.key: c for c in seen.on}
    return [_filled(p, c.days, c.starts, c.ends, c.eye, visit) for p in some if (c := on.get(p["key"]))]


def write(conn, pid, encounter_id, p, corrects=None, ask: str | None = None) -> UUID:
    """One paper and the front desk's task to print it. `ask`: why the physician has to be asked first."""
    need = p.get("need")
    ask = ask or (need == "days" and "Nobody has said for how long. Ask the physician, and write the days on the paper.") or (need == "eye" and "Nobody has said for which eye. Ask the physician, and choose it on the paper.") or None
    detail = ask or ("Something on it was corrected after the first one had gone. Print this one and give it to whoever has the first." if corrects else
                     f"The note says: \u201c{p['said']}\u201d" if p.get("said") else "The physician asked for it when dictating the visit.")
    if p["kind"] == "insurer":
        detail += " Fill in the insurer's own form from it."
    task = _task(conn, pid, encounter_id, "letter", (ASK if ask else "") + ("Corrected: " if corrects else "") + label(p), p["eye"] if p["eye"] in ("OD", "OS", "OU") else None, "frontdesk", detail=detail)
    days = None if need == "days" else p["days"]
    conn.execute("INSERT INTO papers (clinic_id, patient_id, encounter_id, task_id, kind, whom, days, starts, ends, limits, drug, eye, said, corrects) VALUES (current_clinic(), %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                 (pid, encounter_id, task, p["kind"], p["whom"], days, p["starts"] if days == "dates" else None, p["ends"] if days == "dates" else None, p["limits"], p["drug"], p["eye"], (p.get("said") or "")[:600] or None, corrects))
    return task


# ---------- the pages ----------

def _head(conn, encounter_id) -> dict:
    e = conn.execute("SELECT e.patient_id, e.date_of_service, e.signed_at, greatest(e.date_of_service, e.signed_at::date) AS as_of, p.first_name, p.last_name, p.dob, p.insurance_payer_id, p.insurance_member_id, "
                     "u.full_name AS physician, u.npi, c.name AS clinic, c.address_line, c.city, c.state, c.zip, c.phone FROM encounters e JOIN patients p USING (patient_id, clinic_id) "
                     "JOIN users u ON u.user_id = e.provider_id JOIN clinics c ON c.clinic_id = e.clinic_id WHERE e.encounter_id = %s", (encounter_id,)).fetchone()
    place = " ".join(x for x in (e["city"] and e["city"] + ",", e["state"], e["zip"]) if x)
    return {**e, "clinic_address": ", ".join(x for x in (e["address_line"], place, e["phone"]) if x)}


def _versioned(out: dict) -> dict:
    return {**out, "version": hashlib.sha256(repr({**out, "date": None}).encode()).hexdigest()[:16]}


def _purpose(drug: str) -> tuple[str, frozenset] | None:
    asked = cds.read(drug).ingredients
    if drug in ("SLT", "Trabeculectomy"):
        return PURPOSES[1]
    return next(((name, members) for name, members in PURPOSES if asked and asked & members), None)


def facts(conn, p) -> dict:
    """The rows for one drug or treatment, as they stood on the day the visit was signed."""
    e = _head(conn, p["encounter_id"])
    pid, as_of = e["patient_id"], e["as_of"]
    visits = conn.execute("SELECT encounter_id, date_of_service AS day FROM encounters WHERE patient_id = %s AND status IN ('signed', 'billed') AND date_of_service <= %s ORDER BY date_of_service, created_at", (pid, e["date_of_service"])).fetchall()
    notes = audit.read(conn, "notes", conn.execute("SELECT note_id, encounter_id, version, kind, content, created_at::date AS written FROM notes WHERE encounter_id = ANY(%s) AND (kind = 'signed' OR kind = 'amendment' AND NOT content ?| ARRAY['billing_codes', 'glasses']) "
                                                   "ORDER BY version", ([v["encounter_id"] for v in visits],)).fetchall(), "note_id")
    signed = {n["encounter_id"]: n["content"] for n in notes if n["kind"] == "signed"}
    amended = [(v["day"], n) for v in visits for n in notes if n["encounter_id"] == v["encounter_id"] and n["kind"] == "amendment"]
    corrected = {n["encounter_id"] for _, n in amended}
    given = audit.read(conn, "treatments", conn.execute("SELECT treatment_id, name, eye, drug, done_on FROM treatments WHERE patient_id = %s AND removed_at IS NULL AND done_on <= %s ORDER BY done_on, name, eye", (pid, as_of)).fetchall(), "treatment_id")
    listed = audit.read(conn, "medications", conn.execute("SELECT med_id, name, eye, sig, source, recorded_at::date AS since, stopped_at::date AS until, stopped_reason FROM medications WHERE patient_id = %s AND NOT coalesce(mistake, false) AND recorded_at::date <= %s "
                                                          "ORDER BY recorded_at, name, eye", (pid, as_of)).fetchall(), "med_id")
    scans = imaging.studies(conn, "s.patient_id = %s AND s.kind <> 'outside_report' AND (s.encounter_id IS NULL OR e.status IN ('signed', 'billed') AND e.date_of_service <= %s)", (pid, e["date_of_service"]))
    purpose, codes = _purpose(p["drug"]), coding.resource(e["date_of_service"])
    asked = cds.read(p["drug"]).ingredients
    missing = [] if e["insurance_payer_id"] else ["No insurer is on file."]
    if e["insurance_payer_id"] and not e["insurance_member_id"]:
        missing.append("No member number is on file.")
    if not e["npi"]:
        missing.append(f"No NPI is on file for {e['physician']}.")
    eyes = []
    for eye in [p["eye"]] if p["eye"] in ("OD", "OS") else ["OD", "OS"]:
        name, x = EYES[eye], eye.lower()
        mine = lambda r: r["eye"] in (eye, "OU", "NA", None)         # noqa: E731, B023
        which = lambda r: "" if r["eye"] == eye else ", both eyes" if r["eye"] == "OU" else ", eye not recorded"      # noqa: E731, B023
        found: dict = {}
        for v in visits:
            for d in ((signed.get(v["encounter_id"]) or {}).get("billing") or {}).get("icd10_codes") or []:
                of = coding.eye(codes, d)
                if of in (eye, "OU") or of == "NA" and re.match(r"H|E(?:08|09|10|11|13)", d["code"]):
                    found.setdefault(d["code"], {"code": d["code"], "name": d["description"], "days": []})["days"].append(v["day"])
        diagnoses = [{"code": d["code"], "name": d["name"], "first": str(min(d["days"])), "last": str(max(d["days"])), "visits": len(d["days"])} for d in found.values()]
        measured = []
        for v in visits:
            f = (signed.get(v["encounter_id"]) or {}).get("findings") or {}
            row = {"sc": f.get(f"va_sc_{x}"), "cc": f.get(f"va_cc_{x}"), "iop": f.get(f"iop_{x}")}
            if any(z not in (None, "") for z in row.values()):
                measured.append({"day": str(v["day"]), **{k: None if z in (None, "") else str(z) for k, z in row.items()}, "corrected": v["encounter_id"] in corrected})
        treated = [{"day": str(t["done_on"]), "text": t["name"] + (f": {t['drug']}" if t["drug"] else ", drug not recorded" if t["name"].lower().startswith("intravitreal injection") else "") + which(t)} for t in given if mine(t)]
        medicines = [m for m in listed if mine(m) and (not purpose or cds.read(m["name"]).ingredients & purpose[1])]
        tried = [{"text": m["name"] + (f": {letters._words(m['sig'])}" if m["sig"] else "") + (which(m) if m["eye"] != "NA" else ""), "first": str(m["since"]), "first_known": m["source"] != "old system",
                  "last": str(m["until"]) if m["until"] and m["until"] <= as_of else None, "why": letters._words(m["stopped_reason"]) or None if m["until"] and m["until"] <= as_of else None} for m in medicines]
        missing += [f"No reason is written for stopping {m['name']}{'' if m['eye'] == 'NA' else ', ' + EYES.get(m['eye'], 'eye not recorded')} ({_short(m['until'])})."
                    for m in medicines if m["until"] and m["until"] <= as_of and not (m["stopped_reason"] or "").strip()]
        before: dict = {}
        for t in given:
            for i in sorted(cds.read(t["drug"] or "").ingredients & (purpose[1] if purpose else frozenset())) if mine(t) else []:
                before.setdefault(i, []).append(t)
        said = []
        for i, ts in before.items():
            brand = ts[-1]["drug"]
            if {i} & asked:
                continue
            quotes = _quotes(visits, signed, amended, i, eye)
            tried.append({"text": f"{brand}: {len(ts)} time{'s' if len(ts) > 1 else ''}", "first": str(ts[0]["done_on"]), "first_known": True, "last": str(ts[-1]["done_on"]), "why": None})
            said += [{"day": d, "text": q} for d, q in quotes if {"day": d, "text": q} not in said]
            if not quotes:
                missing.append(f"No reason for changing from {brand}, {name}, was found in the signed notes.")
        for m in medicines:
            for i in sorted(cds.read(m["name"]).ingredients - asked) if purpose else []:
                said += [{"day": d, "text": q} for d, q in _quotes(visits, signed, amended, i, eye) if {"day": d, "text": q} not in said]
        reads = []
        for s in reversed(scans):
            sides = {i["laterality"] for i in s["instances"] if i["status"] == "stored"} or {s["eye"]}
            if not sides & {eye, "OU", "unknown", "NA", None}:
                continue
            taken = (s["study_at"] or s["study_local"] or s["date_of_service"] or s["created_at"])
            taken = taken.date() if isinstance(taken, dt.datetime) else taken
            if taken > as_of:
                continue
            what = KINDS.get(s["kind"], "Scan")
            if s["read_status"] == "current":
                reads.append({"day": str(taken), "what": what + ("" if sides == {eye} else ", both eyes" if sides >= {"OD", "OS"} or "OU" in sides else ", eye not recorded"), "text": letters._words(s["interpretation"])})
            elif s["read_status"] != "resolved_no_images" and s["instances"]:
                missing.append(f"{what} of {_short(taken)}, {name}: no read that counts.")
        reads.sort(key=lambda r: r["day"])
        for rows, none in ((diagnoses, "No signed diagnosis names this eye"), (measured, "No vision or pressure was measured at a signed visit"), (treated, "No treatment is on file"),
                           (tried, f"None of the {purpose[0]} is on file" if purpose else "No medicine is on the list"), (reads, "No read of a scan is on file")):
            if not rows:
                missing.append(f"{none}, {name}.")
        eyes.append({"eye": name, "diagnoses": diagnoses, "measured": measured, "treatments": treated, "tried": tried, "said": sorted(said, key=lambda r: r["day"]), "reads": reads})
    return {"kind": "insurer", "clinic": e["clinic"], "clinic_address": e["clinic_address"], "date": str(db.today(conn)), "as_of": str(as_of), "patient": f"{e['first_name']} {e['last_name']}", "dob": str(e["dob"]),
            "insurer": e["insurance_payer_id"], "member": e["insurance_member_id"], "physician": e["physician"], "npi": e["npi"], "visit": str(e["date_of_service"]), "drug": p["drug"], "eye": EYES.get(p["eye"]),
            "purpose": purpose and purpose[0], "eyes": eyes, "corrections": [{"day": str(day), "written": str(n["written"]), "text": letters._words(n["content"].get("text"))} for day, n in amended],
            "missing": list(dict.fromkeys(missing))}


def _quotes(visits, signed, amended, ingredient: str, eye: str) -> list[tuple[str, str]]:
    """The signed sentences that name this drug beside a word about stopping, changing or not working; not those that speak only of the other eye."""
    texts = [(v["day"], (signed.get(v["encounter_id"], {}).get("findings") or {}).get(k)) for v in visits for k in ("assessment_text", "plan_text")] + [(day, n["content"].get("text")) for day, n in amended]
    out = []
    for day, text in texts:
        for s in re.split(r"(?<=[.;!?])\s+|\n+", str(text or "")):
            sides = sr.sides(s)
            if _WHY.search(s) and ingredient in cds.read(s).ingredients and (not sides or eye in sides or "OU" in sides):
                out.append((str(day), letters._words(s)))
    return list(dict.fromkeys(out))


def compose(conn, p) -> dict | None:
    """The page as it reads now; None: something has to be said first (the days, the eye), or the chart may hold two people."""
    if p["kind"] == "work":
        if not p["days"]:
            return None
        e = _head(conn, p["encounter_id"])
        name = f"{e['first_name']} {e['last_name']}"
        return _versioned({"kind": "work", "clinic": e["clinic"], "clinic_address": e["clinic_address"], "date": str(db.today(conn)), "patient": name, "physician": e["physician"], "lines": lines(p, name, e["date_of_service"])})
    if not p["eye"] or join_charts.mixed_up(conn, p["patient_id"], "provider"):
        return None
    return _versioned(facts(conn, p))


ROWS = ("SELECT p.*, t.status AS task_status, t.resolution, t.title LIKE 'Ask the physician first: %%' AND t.status = 'open' AS ask, t.detail AS task_detail, u.full_name AS given_by_name, f.full_name AS filled_by_name, "
        "e.date_of_service, (SELECT g.given_at::date FROM papers g WHERE g.paper_id = p.corrects) AS corrects_given_on FROM papers p JOIN tasks t USING (task_id) JOIN encounters e ON e.encounter_id = p.encounter_id "
        "LEFT JOIN users u ON u.user_id = p.given_by LEFT JOIN users f ON f.user_id = p.filled_by ")


def of_visit(conn, encounter_id) -> list[dict]:
    """For the signed visit: which papers there are and what became of them."""
    rows = audit.read(conn, "papers", conn.execute(ROWS + "WHERE p.encounter_id = %s ORDER BY p.created_at, p.paper_id", (encounter_id,)).fetchall(), "paper_id")
    return [{"paper_id": r["paper_id"], "label": label(r), "says": _says(r), "how": r["how"], "corrects": r["corrects"], "task_status": r["task_status"], "resolution": r["resolution"], "ask": r["ask"],
             "given_on": r["given_at"] and str(r["given_at"].date())} for r in rows]


@app.get("/papers/{paper_id}", dependencies=[Depends(auth.require_role(*FRONT))])
def get_paper(paper_id: UUID, conn=conn_for):
    """The paper to print. One that has gone reads as it went."""
    r = conn.execute(ROWS + "WHERE p.paper_id = %s", (paper_id,)).fetchone()
    if not r:
        raise HTTPException(404, "paper not found")
    audit.read(conn, "papers", [r], "paper_id")
    audit.read(conn, "patients", [r], "patient_id")
    shared = not r["content"] and r["kind"] == "insurer" and join_charts.mixed_up(conn, r["patient_id"], "frontdesk")
    return {**{k: v for k, v in r.items() if k not in ("clinic_id", "given_by", "filled_by")}, "label": label(r), "content": r["content"] or compose(conn, r), "blocked": BLOCKED if shared else None}


class Told(BaseModel):
    """What the physician told the front desk: the days, or the eye. `limits` False: without the limits."""
    model_config = ConfigDict(extra="forbid")
    days: Literal["dates", "visit only"] | None = None
    starts: dt.date | None = None
    ends: dt.date | None = None
    eye: Literal["OD", "OS", "OU"] | None = None
    limits: bool = True


@app.post("/papers/{paper_id}/told", dependencies=[Depends(auth.require_role(*FRONT))])
def paper_told(paper_id: UUID, body: Told, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """The physician was asked: their answer stands on the paper, with who wrote it down, and it can be printed."""
    p = conn.execute("SELECT p.*, t.status AS task_status, e.date_of_service FROM papers p JOIN tasks t USING (task_id) JOIN encounters e ON e.encounter_id = p.encounter_id WHERE paper_id = %s FOR UPDATE OF p", (paper_id,)).fetchone()
    if not p:
        raise HTTPException(404, "paper not found")
    if p["given_at"] or p["task_status"] != "open":
        raise HTTPException(409, "this paper has already gone or was closed")
    if not (body.days if p["kind"] == "work" else body.eye):
        raise HTTPException(422, "say for which days" if p["kind"] == "work" else "say for which eye")
    n = _filled(p, body.days, body.starts, body.ends, body.eye, p["date_of_service"])
    conn.execute("UPDATE papers SET days = %s, starts = %s, ends = %s, eye = %s, limits = %s, filled_by = %s, filled_at = now() WHERE paper_id = %s",
                 (n["days"], n["starts"], n["ends"], n["eye"], n["limits"] if body.limits else [], user["sub"], paper_id))
    conn.execute("UPDATE tasks SET title = left(%s::text || %s::text, 300), eye = %s, detail = concat_ws(E'\n', detail, %s::text) WHERE task_id = %s",
                 ("Corrected: " if p["corrects"] else "", label(n), n["eye"] if n["eye"] in ("OD", "OS", "OU") else None, f"The physician was asked: {_says({**n, 'limits': n['limits'] if body.limits else []}) or EYES[n['eye']]}", p["task_id"]))
    return {"status": "written"}


class Given(BaseModel):
    model_config = ConfigDict(extra="forbid")
    how: Literal["given to the patient", "mailed", "faxed", "sent another way"]
    version: str = Field(max_length=16)          # content.version of the paper that was printed


@app.post("/papers/{paper_id}/given")
def paper_given(paper_id: UUID, body: Given, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """The printed paper has gone: what it said stays on file and the task ends. An insurer's sheet leaves a new one: the insurer still has to answer."""
    p = conn.execute("SELECT p.*, t.title FROM papers p JOIN tasks t USING (task_id) WHERE paper_id = %s FOR UPDATE OF p", (paper_id,)).fetchone()
    if not p:
        raise HTTPException(404, "paper not found")
    if p["given_at"]:
        raise HTTPException(409, "this paper has already been recorded as given")
    if p["title"].startswith(ASK):
        raise HTTPException(409, "ask the physician first, and write down here what they said")
    content = compose(conn, p)
    if not content or content["version"] != body.version:
        raise HTTPException(409, "this paper has changed since it was opened (something on the chart was corrected): print it again")
    if not conn.execute("UPDATE tasks SET status = 'done', done_at = now(), done_by = %s, resolution = %s WHERE task_id = %s AND status = 'open' RETURNING 1",
                        (user["sub"], body.how[0].upper() + body.how[1:] + ".", p["task_id"])).fetchone():
        raise HTTPException(409, "this paper was closed as not given")
    conn.execute("UPDATE papers SET given_at = now(), given_by = %s, how = %s, content = %s WHERE paper_id = %s", (user["sub"], body.how, Jsonb(content), paper_id))
    if p["kind"] == "insurer" and not p["corrects"]:
        _task(conn, p["patient_id"], p["encounter_id"], "clinical", f"Insurer's answer: {p['drug']}" + (f", {EYES[p['eye']]}" if p["eye"] in EYES else ""), p["eye"] if p["eye"] in EYES else None, "frontdesk",
              due=db.today(conn) + dt.timedelta(days=ANSWER_DAYS), detail="The facts have gone to the insurer. When the answer is there, write it under prior authorizations on the patient's page and close this with it.")
    return {"status": "given"}


# ---------- when something is corrected ----------

_ABOUT = re.compile(r"\b(?:work\w*|school|gym|sports?|swim\w*|note|excus\w*|slip|off|limits?|restrict\w*|lift\w*|driv\w*|duty|days?|weeks?|until|through)\b", re.I)


def _hold(conn, p, text: str) -> None:
    conn.execute("UPDATE tasks SET title = left(%(a)s::text || replace(title, %(a)s::text, ''), 300), detail = %(d)s WHERE task_id = %(t)s AND status = 'open'",
                 {"a": ASK, "t": p["task_id"], "d": f"The correction of the note says: \u201c{letters._words(text)[:400]}\u201d Ask the physician whether this paper should go, and what it should say."})


def note_corrected(conn, encounter_id, text: str) -> None:
    """The signed note was amended. Papers that have not gone wait for the physician unless the correction is about the eyes alone (the closed list of letters.py), or names nothing of the insurer's sheet;
    a note for work that has gone gets a successor when the correction may speak of it. Words that ask for a paper that is not there yet make one, and somebody asks."""
    conn.execute("SELECT 1 FROM papers WHERE encounter_id = %s ORDER BY paper_id FOR UPDATE", (encounter_id,))
    rows = conn.execute("SELECT p.*, t.status AS task_status FROM papers p JOIN tasks t USING (task_id) WHERE p.encounter_id = %s ORDER BY p.created_at, p.paper_id", (encounter_id,)).fetchall()
    e = conn.execute("SELECT patient_id, date_of_service FROM encounters WHERE encounter_id = %s", (encounter_id,)).fetchone()
    harmless = not any(map(letters._correction, letters._sentences(text)))
    names = cds.read(text).ingredients
    for p in rows:
        mine = not harmless if p["kind"] == "work" else bool(names & cds.read(p["drug"]).ingredients or re.search(rf"\b(?:auth\w*|insur\w*|sheet|{re.escape(p['drug'])})\b", text, re.I))
        if p["task_status"] == "open" and mine:
            _hold(conn, p, text)
        elif p["given_at"] and p["kind"] == "work" and _ABOUT.search(text) and not harmless and not any(q["corrects"] == p["paper_id"] and q["task_status"] == "open" for q in rows):
            write(conn, e["patient_id"], encounter_id, {**p, "need": "days"}, corrects=p["paper_id"],
                  ask=f"The first one has gone, and the correction of the note says: \u201c{letters._words(text)[:400]}\u201d Ask the physician whether a new one is needed, and for which days. If not, close this as not done.")
    for a in paper_words.read(text, e["date_of_service"]):
        if not any((p["kind"], p["whom"], (p["drug"] or "").lower()) == (a["kind"], a["whom"], (a["drug"] or "").lower()) for p in rows):
            write(conn, e["patient_id"], encounter_id, {**a, "need": "days" if a["kind"] == "work" else None if a["eye"] else "eye", "said": letters._words(a["said"])},
                  ask=f"It was asked for in a correction of the note: \u201c{letters._words(a['said'])[:400]}\u201d Ask the physician " + ("for which days." if a["kind"] == "work" else "for which eye." if not a["eye"] else "whether it should go now."))


def _rows(c: dict) -> set[str]:
    """Every fact that stands on a sheet, without what only names or counts."""
    return {repr((e["eye"], k, sorted((a, b) for a, b in r.items() if a not in ("corrected", "last", "visits")))) for e in c["eyes"] for k in ("diagnoses", "measured", "treatments", "tried", "said", "reads") for r in e[k]} | \
        {repr((x["day"], x["text"])) for x in c["corrections"]}


def _stale(old: dict, new: dict) -> bool:
    """Is something on the printed sheet not true any more, or was a note on it corrected since? What came later is no reason."""
    return bool(_rows(old) - _rows(new)) or len(new["corrections"]) > len(old["corrections"])


def look(clinic, user, patient_id) -> None:
    """Something on the chart was corrected and is saved: is a sheet that has gone to the insurer still true? Then a corrected one is written. In a transaction of its own, like summary.look (which calls it)."""
    try:
        with db.scoped(clinic, user) as conn:
            for p in conn.execute("SELECT p.* FROM papers p WHERE patient_id = %s AND kind = 'insurer' AND given_at IS NOT NULL AND NOT EXISTS (SELECT 1 FROM papers q JOIN tasks t USING (task_id) WHERE q.corrects = p.paper_id) "
                                  "ORDER BY created_at FOR UPDATE", (patient_id,)).fetchall():
                now = compose(conn, p)
                if now and _stale(p["content"], now):
                    write(conn, patient_id, p["encounter_id"], {**p, "need": None}, corrects=p["paper_id"])
    except Exception as exc:
        log.error("insurer's sheet not checked: %s", logsafe.error(exc))
