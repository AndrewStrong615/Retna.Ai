"""The page a patient takes home, written from the signed note (migration 044).

The medicines come first: which eye, how to use it, and whether it was prescribed today, changed, goes on or is stopped. Then what was done, the diagnosis in the code's official
words, the plan as the doctor wrote it, the next visit, tests still to come and whom to call. Nobody writes it and nothing is summarised: every line is something a physician
signed or something that stands on the chart. Where the clinic has not written down what a patient needs to know ("which eye?"), the page says "ask us" and the person who prints it is told.

A page that was printed and is not true any more (the note was corrected, a medicine was stopped later) becomes one task for the front desk: the patient has the old one at home.
"""
import hashlib
import re
from types import SimpleNamespace
from uuid import UUID

from fastapi import Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import audit, auth, cds, coding, db, letters, med_list, treatments
from .main import FRONT, _task, app, conn_for
from .textcheck import required_text, trim

EYES = {"OD": "right eye", "OS": "left eye", "OU": "both eyes"}
ASK = "ask us before you leave"

# ---------- words a patient can read ----------
# Only abbreviations with one meaning are written out; anything else stays as signed (and the front desk is told, see _short).
_TIMES = {"bid": "twice a day", "tid": "three times a day", "qid": "four times a day", "qd": "once a day", "qod": "every other day", "qhs": "at bedtime", "qam": "every morning",
          "qpm": "every evening", "prn": "as needed", "qh": "every hour"}
_DOTTED = re.compile(r"\b([bqt])\.\s?(i|h|o)\.\s?(d|s)\b\.?", re.I)
_TIME = re.compile(rf"\b({'|'.join(_TIMES)})\b", re.I)
_EVERY = re.compile(r"\bq\s?(\d{1,2})(?:\s?-\s?(\d{1,2}))?\s?(?:hours?|hrs?|h)\b", re.I)
_FOR = re.compile(r"\bx\s?(\d{1,2})\s?(days?|weeks?|months?|d|wks?)\b", re.I)
_UNITS = {"d": "day", "wk": "week", "wks": "week"}
# what is left over in directions: "ac", "gtt", "q4", "ut dict". Units and the eyes (explained at the foot of the page) are no riddle.
_SHORT = re.compile(r"\b(?!(?:mg|mcg|ml|pm|am|od|os|ou|dr|mm|hrs?)\b)(?:q(?!uarter|uick|uiet|uit|uestion)\w*|ac|pc|ut|dict|hs|[b-df-hj-np-tv-xz]{2,})\b", re.I)


def plain(text: str | None, directions=False) -> str:
    """The same words with the doctors' shorthand for "how often" written out."""
    def lasting(m):
        unit = _UNITS.get(m[2].lower(), m[2].lower().rstrip("s"))
        return f"for {m[1]} {unit}{'' if m[1] == '1' else 's'}"
    t = _DOTTED.sub(lambda m: m[1] + m[2] + m[3], trim(text or ""))
    t = _EVERY.sub(lambda m: "every hour" if m[1] == "1" and not m[2] else f"every {m[1]}{f' to {m[2]}' if m[2] else ''} hours", t)
    t = _TIME.sub(lambda m: _TIMES[m[1].lower()], _FOR.sub(lasting, t))
    if directions:      # in a plan "po" and "hs" can be something else
        t = re.sub(r"\bhs\b", "at bedtime", re.sub(r"\bpo\b", "by mouth", re.sub(r"\bgtts\b", "drops", re.sub(r"\bgtt\b", "drop", t, flags=re.I), flags=re.I), flags=re.I), flags=re.I)
    return t


# ---------- the medicines ----------

_ON = re.compile(r"\b(?:continue|continuing|keep|keep using|keep taking|stay on|remain on|goes on with)\b", re.I)
_START = re.compile(r"\b(?:start|starting|begin|add)\b", re.I)
_NO_EYE_NEEDED = re.compile(r"\b(?:areds|vitamins?|omega|fish oil|supplements?|lutein|compress\w*|scrubs?|wipes?)\b", re.I)


def _says(plan: str, name: str) -> str:
    """Does the plan start this medicine or go on with it? Only a label on the page: when the plan says neither, or both, it is "Prescribed today"."""
    drugs = {w for w in med_list.drugs(name) if len(w) > 3}
    seen = set()
    for part in re.split(r"[.;,\n]\s|\bthen\b|\band (?=start|begin|add|continue|keep|stop)", plan or ""):
        if drugs & set(re.findall(r"[a-z]+", part.lower())):
            seen.add("on" if _ON.search(part) and not _START.search(part) else "start" if _START.search(part) and not _ON.search(part) else "?")
    return {"on": "Continue", "start": "New"}.get(seen.pop(), "Prescribed today") if len(seen) == 1 else "Prescribed today"


def _medicines(conn, e, note, asked: list[str]) -> tuple[list[dict], list[str], list[str]]:
    """(the table, other medicines on the list, what the front desk has to know). From the chart's list, which signing changed, so the page and the chart cannot say two things."""
    rows = audit.read(conn, "medications", conn.execute(
        "SELECT *, recorded_at < %(s)s AS before, stopped_at::date AS stopped_on, stopped_at >= %(s)s AS stopped_since FROM medications WHERE patient_id = %(p)s AND (stopped_at IS NULL OR stopped_at >= %(s)s) "
        "ORDER BY recorded_at, name, eye", {"p": e["patient_id"], "s": e["signed_at"]}).fetchall(), "med_id")
    meds = [SimpleNamespace(**m) for m in note.get("medications") or []]
    named = {r["med_id"]: meds[i] for i, some in med_list.continued([r for r in rows if r["before"]], meds).items() for r in some}
    plan = (note.get("findings") or {}).get("plan_text") or ""
    here = {r["med_id"]: r for r in rows if r["encounter_id"] == e["encounter_id"]}
    old_of = {r["replaced_by"]: r for r in rows if r["replaced_by"]}
    table, other, tell = [], [], []

    def line(r, status, was=None, said=None):
        how = plain(r["sig"], True)
        vague = not med_list._directions(r["sig"], r["eye"])
        if vague:
            how = "as before" if status in ("Continue", "No change") and re.search(r"continu|same|unchanged|before", f"{r['sig'] or ''} {said.sig if said else ''}", re.I) else ""
        eye, drop = EYES.get(r["eye"], ""), med_list._kind(r) == "eye"
        if status not in ("Stop", "Ask us"):
            if not how:
                tell.append(f"{r['name']}: no directions are written down. Ask the physician before the patient leaves.")
            if not eye and (drop or r["med_id"] in here and med_list._kind(r) != "body" and not _NO_EYE_NEEDED.search(r["name"])):
                tell.append(f"{r['name']}: the eye is not written down. If it goes into an eye, ask the physician which one.")
            if odd := _SHORT.findall(how):
                tell.append(f"{r['name']}: \u201c{'\u201d, \u201c'.join(dict.fromkeys(odd))}\u201d is an abbreviation the patient may not know. Explain it.")
        table.append({"name": r["name"], "eye": eye or (f"which eye? {ASK}" if drop and status != "Stop" else ""), "status": status, "was": was,
                      "how": "" if status == "Stop" else f"Is it stopped? {ASK[0].upper()}{ASK[1:]}." if status == "Ask us" else how or f"how to use it: {ASK}"})

    for r in rows:
        if r["replaced_by"] in here:
            continue                                                         # its new line says what it was
        if r["stopped_at"]:
            if r["stopped_encounter"] == e["encounter_id"]:
                rest = {"right": "OD", "left": "OS"}.get((re.match(r"stopped for the (right|left) eye", r["stopped_reason"] or "") or ["", ""])[1])
                line({**r, "eye": rest or r["eye"]}, "Stop")
            else:
                line(r, "Stop", was=f"stopped on {_day(r['stopped_on'])}, after this visit")
        elif med_list.label(r) in asked:
            line(r, "Ask us")
        elif old := old_of.get(r["med_id"]):
            line(r, "Changed", was="before: " + (plain(old["sig"], True) or "no directions on file"))
        elif r["med_id"] in here and not any(m.name == r["name"] and m.eye == r["eye"] for m in meds) and \
                any(x["stopped_encounter"] == e["encounter_id"] and x["name"] == r["name"] and x["sig"] == r["sig"] and x["eye"] == "OU" for x in rows):
            line(r, "Continue", was="this eye only")                         # the other eye's half was stopped
        elif r["med_id"] in here:
            line(r, _says(plan, r["name"]))
        elif r["med_id"] in named or med_list._kind(r) == "eye" or r["source"] == "signed visit":
            line(r, "No change", said=named.get(r["med_id"]))
        else:
            other.append(r["name"])
    order = ["New", "Prescribed today", "Changed", "Ask us", "Continue", "No change", "Stop"]
    return sorted(table, key=lambda x: order.index(x["status"])), other, tell


# ---------- the page ----------

def _day(d) -> str:
    return f"{d:%B} {d.day}, {d.year}"


def _asks(conn, e) -> list[str]:
    """The open questions of this visit about the medication list (/sign writes them when nobody answered)."""
    start = "Medication list: is it stopped? "
    return [r["title"][len(start):] for r in conn.execute("SELECT title FROM tasks WHERE encounter_id = %s AND kind = 'clinical' AND status = 'open' AND title LIKE %s", (e["encounter_id"], start + "%")).fetchall()]


def _visit(conn, encounter_id):
    e = conn.execute("SELECT e.encounter_id, e.patient_id, e.date_of_service, e.status, e.signed_at, p.first_name, p.last_name, p.dob, p.language, p.needs_interpreter, u.full_name AS physician, c.name AS clinic, "
                     "c.address_line, c.city, c.state, c.zip, c.phone FROM encounters e JOIN patients p USING (patient_id, clinic_id) JOIN users u ON u.user_id = e.provider_id "
                     "JOIN clinics c ON c.clinic_id = e.clinic_id WHERE e.encounter_id = %s", (encounter_id,)).fetchone()
    if not e:
        raise HTTPException(404, "visit not found")
    if e["status"] not in ("signed", "billed"):
        raise HTTPException(409, "the take-home page is written when the visit is signed")
    return e


def compose(conn, e) -> tuple[dict, list[str]]:
    """The page as it reads now, and what the person who prints it has to know (not on the paper)."""
    eid, pid = e["encounter_id"], e["patient_id"]
    get = lambda table, key, q, **p: audit.read(conn, table, conn.execute(q, {"e": eid, "p": pid, **p}).fetchall(), key)
    notes = get("notes", "note_id", "SELECT note_id, kind, content, created_at::date AS day FROM notes WHERE encounter_id = %(e)s AND (kind = 'signed' OR kind = 'amendment' AND NOT content ? 'billing_codes') ORDER BY version")
    note = next(n for n in notes if n["kind"] == "signed")["content"]
    surname = letters._doctor_named_like(conn, e)
    say = lambda t: letters._words(t, surname)
    tell = []
    # a correction that only sends or stops a letter is no news for the patient
    fixes = [{"day": _day(n["day"]), "text": say(n["content"].get("text"))} for n in notes if n["kind"] == "amendment"
             and not all(letters._correction(s) in ("ask", "refuse") for s in letters._sentences(n["content"].get("text")) or [""])]
    newer = conn.execute("SELECT date_of_service FROM encounters WHERE patient_id = %s AND status IN ('signed', 'billed') AND signed_at > %s ORDER BY signed_at DESC LIMIT 1", (pid, e["signed_at"])).fetchone()
    asked = _asks(conn, e)
    meds, other, about = ([], [], []) if newer else _medicines(conn, e, note, [a[:300] for a in asked])
    # a drug the plan or a correction names and no line has ("add to plan text only"): the page must not pass over it, whatever was meant
    drugs = lambda t: cds.read(t or "").ingredients
    words = " ".join([(note.get("findings") or {}).get("plan_text") or "", *(f["text"] for f in fixes)])
    given = frozenset().union(*map(drugs, treatments.heard(words))) - _ALSO_DROPS         # injected here, not used at home
    listed = given.union(*(drugs(x) for x in [m["name"] for m in meds] + other))
    also = sorted({w for s in letters._sentences(words) for w in drugs(s)} - listed) if not newer else []
    for m in meds:
        m["corrected"] = any(drugs(m["name"]) & drugs(f["text"]) for f in fixes)
    which = bool(conn.execute("SELECT 1 FROM tasks WHERE encounter_id = %s AND status = 'open' AND title = 'Medication list: which medication does the plan stop?'", (eid,)).fetchone())

    wrong = {(r["code"], r["eye"]) for r in conn.execute("SELECT code, eye FROM problems WHERE encounter_id = %s AND status = 'mistake'", (eid,)).fetchall()}
    official = coding.icd10(e["date_of_service"])
    codes = [d for d in (note.get("billing") or {}).get("icd10_codes") or [] if (d["code"], d.get("eye")) not in wrong]
    done = get("treatments", "treatment_id", "SELECT treatment_id, name, eye, drug FROM treatments WHERE encounter_id = %(e)s AND removed_at IS NULL ORDER BY recorded_at, name, eye")
    visits = get("appointments", "appointment_id", "SELECT a.appointment_id, to_char(a.starts_at, 'FMDay, FMMonth FMDD, YYYY, FMHH12:MI AM') AS at, u.full_name AS physician FROM appointments a "
                 "JOIN users u ON u.user_id = a.provider_id WHERE a.patient_id = %(p)s AND a.status = 'scheduled' AND a.starts_at > now() ORDER BY a.starts_at LIMIT 6")
    due = get("recalls", "recall_id", "SELECT recall_id, due_on FROM recalls WHERE patient_id = %(p)s AND status = 'due' ORDER BY due_on LIMIT 6")
    orders = get("tasks", "task_id", "SELECT task_id, title, eye, urgent FROM tasks WHERE patient_id = %(p)s AND status = 'open' AND kind IN ('order', 'referral') ORDER BY urgent DESC, created_at, title")
    calls = get("tasks", "task_id", "SELECT task_id, title FROM tasks WHERE encounter_id = %(e)s AND status = 'open' AND kind = 'rx' ORDER BY title")
    today = db.today(conn)
    plan, back = say((note.get("findings") or {}).get("plan_text")), say(note.get("follow_up"))
    place = " ".join(x for x in (e["city"] and e["city"] + ",", e["state"], e["zip"]) if x)
    named = lambda t: t["title"] + (f", {EYES[t['eye']]}" if t["eye"] in EYES and not re.search(r"\b(?:right|left|both|O[DSU])\b", t["title"], re.I) else "")
    page = {"clinic": e["clinic"], "address": ", ".join(x for x in (e["address_line"], place) if x), "phone": e["phone"],
            "patient": f"{e['first_name']} {e['last_name']}", "dob": _day(e["dob"]), "visit": _day(e["date_of_service"]), "physician": e["physician"],
            "interpreter": (e["language"] or "language not on file") if e["needs_interpreter"] else None,
            "corrections": fixes, "medicines": meds, "other_medicines": other, "also_named": also, "which_stops": which and not newer, "newer_visit": _day(newer["date_of_service"]) if newer else None,
            "done": [{"name": t["name"] + (f", {EYES[t['eye']]}" if t["eye"] in EYES else ""), "drug": t["drug"]} for t in done],
            "diagnoses": list(dict.fromkeys(official.get(d["code"]) or d.get("description") or d["code"] for d in codes)),
            "plan": plain(plan) or None, "follow_up": plain(back) if back and back.lower() not in plan.lower() else None,
            "visits": [f"{v['at']}, with {v['physician']}" for v in visits],
            "to_book": [f"Not booked yet: please book a visit for about {_day(r['due_on'])}." if r["due_on"] >= today else f"Not booked yet: this visit was due on {_day(r['due_on'])}. Please book it now." for r in due],
            "orders": [("Soon: " if t["urgent"] else "") + named(t) for t in orders]}
    if newer:
        tell.append(f"There is a newer signed visit ({_day(newer['date_of_service'])}). Its page has the medicines as they are now: give the patient that one.")
    if page["interpreter"]:
        tell.append(f"This patient needs an interpreter ({page['interpreter']}). The page is in English: go through it together with the interpreter.")
    for a in asked:
        tell.append(f"Nobody has said yet whether this is stopped: {a}. Ask the physician before the patient leaves.")
    if which:
        tell.append("The plan stops a medicine that was not found on the list. Ask the physician which one before the patient leaves.")
    if also:
        tell.append(f"The doctor's plan speaks of {', '.join(also)}, but no such medicine was prescribed or is on the list. Ask the physician whether the patient should use it, and how.")
    tell += about
    if calls:
        tell.append("Not at the pharmacy yet: " + "; ".join(re.sub(r"^Prescription not sent electronically: (?:\(sending failed\) )?", "", t["title"]) for t in calls) + ". See the technician's tasks.")
    if due:
        tell.append("A return visit is not booked yet. Book it first, then print: the page will show the day and time.")
    if re.search(r"\[[A-Z]{3,}\]", f"{plan} {back} {fixes}"):
        tell.append("A date, name or number is hidden in the doctor's words (in square brackets). Write it on the paper by hand.")
    if not e["phone"]:
        tell.append("The clinic's phone number is not on file, so the page does not say where to call. An administrator can add it under Balances.")
    return {**page, "version": hashlib.sha256(repr(page).encode()).hexdigest()[:16]}, tell


def _medical(page: dict, with_medicines: bool) -> tuple:
    """What a patient would do something wrong with if it were old. A visit that was booked since, the clinic's address, or the drug that was filled in are not worth a call."""
    return (page["corrections"], page["diagnoses"], [d["name"] for d in page["done"]], *([page["medicines"], page["which_stops"]] if with_medicines else []))


_ALSO_DROPS = {"dexamethasone", "vancomycin", "ceftazidime", "ganciclovir", "methotrexate"}      # injected into eyes, and prescribed for home as well

OUT_OF_DATE = "Take-home page is out of date: tell the patient"


def _alone(conn, encounter_id) -> None:
    """One at a time for this visit's page: printing it, and looking whether the printed one is still true. A lock of its own: the visit's row would close a circle with the letters and the claim."""
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('summary ' || %s, 0))", (str(encounter_id),))


def changed(conn, patient_id, encounter_id=None) -> None:
    """Something on the chart was corrected or stopped (that visit's note, or the medicines: then the newest visit's page counts). If the patient has a printed page that says otherwise, the front
    desk calls them. Call it after the change itself is written: a page printed at this moment is either refused (it is out of date) or found here."""
    if encounter_id is None:
        last = conn.execute("SELECT encounter_id FROM encounters WHERE patient_id = %s AND status IN ('signed', 'billed') ORDER BY signed_at DESC LIMIT 1", (patient_id,)).fetchone()
        encounter_id = last and last["encounter_id"]
    if not encounter_id:
        return
    _alone(conn, encounter_id)
    was = conn.execute("SELECT content, printed_at::date AS day FROM visit_summaries WHERE encounter_id = %s ORDER BY printed_at DESC LIMIT 1", (encounter_id,)).fetchone()
    if not was:
        return
    now, _ = compose(conn, _visit(conn, encounter_id))
    both = not now["newer_visit"] and not was["content"]["newer_visit"]
    if _medical(now, both) == _medical(was["content"], both):
        return
    if not conn.execute("UPDATE tasks SET detail = concat_ws(E'\\n', detail, 'Changed again on ' || current_date || '.') WHERE encounter_id = %s AND title = %s AND status = 'open' RETURNING 1",
                        (encounter_id, OUT_OF_DATE)).fetchone():
        _task(conn, patient_id, encounter_id, "clinical", OUT_OF_DATE, None, "frontdesk",
              detail=f"The page of the visit on {now['visit']} was printed on {_day(was['day'])}. Since then the note was corrected or a medicine was changed. Open the new page, tell the patient what is "
                     "different and give or mail it to them. Close with how they were told.")


@app.get("/encounters/{encounter_id}/summary", dependencies=[Depends(auth.require_role(*FRONT))])
def get_summary(encounter_id: UUID, conn=conn_for):
    e = _visit(conn, encounter_id)
    audit.read(conn, "patients", [e], "patient_id")
    page, tell = compose(conn, e)
    last = conn.execute("SELECT s.summary_id, s.content, s.printed_at::date AS day, u.full_name AS by FROM visit_summaries s JOIN users u ON u.user_id = s.printed_by WHERE s.encounter_id = %s "
                        "ORDER BY s.printed_at DESC LIMIT 1", (encounter_id,)).fetchone()
    both = last and not page["newer_visit"] and not last["content"]["newer_visit"]
    return {"encounter_id": encounter_id, "patient_id": e["patient_id"], "content": page, "tell": tell,
            "printed": last and {"on": _day(last["day"]), "by": last["by"], "out_of_date": _medical(page, both) != _medical(last["content"], both)}}


class Printed(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str = Field(max_length=16)   # content.version of the page on the screen


@app.post("/encounters/{encounter_id}/summary/printed", status_code=201)
def summary_printed(encounter_id: UUID, body: Printed, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """Just before the printer: keeps what the patient gets. Refused when the page on the screen is not the page any more."""
    _alone(conn, encounter_id)
    e = _visit(conn, encounter_id)
    page, _ = compose(conn, e)
    if page["version"] != body.version:
        raise HTTPException(409, "This page has changed since it was opened. Look at it again, then print.")
    conn.execute("INSERT INTO visit_summaries (clinic_id, patient_id, encounter_id, content, printed_by) VALUES (current_clinic(), %s, %s, %s, %s)", (e["patient_id"], encounter_id, Jsonb(page), user["sub"]))
    return {"status": "printed"}


# ---------- the clinic's own name, address and phone ----------

DETAILS = "name, address_line, city, state, zip, phone"


class Details(BaseModel):
    """All of it, as it goes on the take-home page, on letters and (name and address) on insurance claims."""
    model_config = ConfigDict(extra="forbid")
    name: required_text(2, 60)
    address_line: required_text(3, 55)      # the longest an 837 claim takes
    city: required_text(2, 30)
    state: required_text(1, 2)
    zip: required_text(1, 10)
    phone: required_text(1, 40)

    @field_validator("state")
    @classmethod
    def _state(cls, v):
        if not re.fullmatch(r"[A-Za-z]{2}", v):
            raise ValueError("write the state as two letters, like TX")
        return v.upper()

    @field_validator("zip")
    @classmethod
    def _zip(cls, v):
        if not re.fullmatch(r"[0-9]{5}(?:-[0-9]{4})?", v):
            raise ValueError("write the ZIP code as 75201 or 75201-1234")
        return v

    @field_validator("phone")
    @classmethod
    def _phone(cls, v):
        m = re.fullmatch(r"(?:\+?1[ .-]?)?\(?([2-9][0-9]{2})\)?[ .-]*([0-9]{3})[ .-]*([0-9]{4})(?:,? *(?:ext\.?|x) *([0-9]{1,6}))?", v, re.I)
        if not m:
            raise ValueError("write the phone number with its area code, like (214) 555-0100")
        return f"({m[1]}) {m[2]}-{m[3]}" + (f" ext. {m[4]}" if m[4] else "")


@app.get("/clinic/details", dependencies=[Depends(auth.current_user)])
def clinic_details(conn=conn_for):
    return conn.execute(f"SELECT {DETAILS} FROM clinics WHERE clinic_id = current_clinic()").fetchone()


@app.put("/clinic/details", dependencies=[Depends(auth.require_role("admin"))])
def set_clinic_details(body: Details, conn=conn_for):
    old = conn.execute(f"SELECT clinic_id, {DETAILS} FROM clinics WHERE clinic_id = current_clinic() FOR NO KEY UPDATE").fetchone()
    new = conn.execute("UPDATE clinics SET name = %(name)s, address_line = %(address_line)s, city = %(city)s, state = %(state)s, zip = %(zip)s, phone = %(phone)s WHERE clinic_id = current_clinic() "
                       f"RETURNING {DETAILS}", body.model_dump()).fetchone()
    audit.event(conn, "ADMIN", "clinics", old["clinic_id"], {k: [old[k], new[k]] for k in new if old[k] != new[k]})
    return new
