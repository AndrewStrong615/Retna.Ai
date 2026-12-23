"""Letters to other doctors, written from the signed note (migration 039).

"Letter to primary care" in a plan used to do nothing: no letter, no task, no question. Now signing writes it: when the plan (or the dictation, if the
plan says nothing about it) asks for a letter, and once for a referring doctor who is new on the patient's file. The signing window names each letter and
the physician can take it off. The front desk gets one task, prints the letter and records how it went. This app sends nothing.

The text holds only what was signed: the note's own words, the technician's numbers in it, and the corrections added since. Nothing is summarised.
"""
import hashlib
import re
from typing import Literal
from uuid import UUID

from fastapi import Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, coverage, db
from .main import FRONT, _task, app, conn_for
from .textcheck import required_text, trim

# ---------- is a letter asked for, and to whom? ----------

_NAMED = r"(?:dr|doctor) (?!(?:dr|to|about|that|and|for|with|know|who|in|on|today|at|is|the|or|if)\b)[a-z][\w'-]+"
_PRIMARY = (r"(?:pcp|primary(?: care)?(?: (?:doctor|dr|physician|provider|team|clinic|office))?|family (?:doctor|physician|medicine|practice|practitioner)|general practitioner|"
            r"gp|internist|(?:regular|medical) doctor)")
_REFERRING = r"(?:(?:the )?referring (?:\w+ )?(?:doctor|dr|physician|provider|optometrist|ophthalmologist|clinic|office)|(?:doctor|optometrist|physician) who (?:referred|sent) (?:her|him|them|the patient))"
_OTHER = (r"(?:(?:\w+ )?(?:endocrinolog|cardiolog|rheumatolog|neurolog|nephrolog|oncolog|dermatolog|pulmonolog|hematolog|gyn[ae]?ecolog|urolog)\w+|allergist|p[ae]?ediatrician|psychiatrist|"
          r"obstetrician|optometrist|ophthalmologist|(?:\w+ )?(?:surgeon|specialist)|(?:diabetes|eye|kidney|heart|other|outside) (?:doctor|clinic|team))")
_WHO = rf"(?:(?:the|her|his|their|your|a|an|patient's|pt's) )*(?:{_REFERRING}|{_PRIMARY}|{_OTHER}|{_NAMED})\b(?!'s? (?:exam|visit|note|report))(?:,? {_NAMED})?"
_W = r"(?!(?:from|to|no|not|if|because)\b)[\w'/-]+"                      # a word between "letter" and "to"
_LETTER = r"(?:letters?|messages?|notes?|reports?|cop(?:y|ies)|summary|update|findings|results|fax|e-?mail)"
_ASKS = [re.compile(p, re.I) for p in (
    rf"\b{_LETTER} (?:{_W} ){{0,6}}?(?:to go to|to|for) (?P<to>{_WHO})",
    rf"\bsend (?P<to>{_WHO}) (?:an?|the|this|our) (?:\w+ )?{_LETTER}\b",
    rf"\b(?:fax|mail|forward) to (?P<to>{_WHO})",
    rf"\b(?:send|fax|mail|forward)(?!(?: \w+)? (?:her|him|them|patient|pt|back|over)\b) (?:{_W} ){{1,6}}?to (?P<to>{_WHO})",
    rf"\b(?P<tell>inform|notify|update|tell|alert|message|write(?: to)?|fax|e-?mail|cc:?|copy)(?: to)? (?P<to>{_WHO})",
    rf"\b(?P<tell>let) (?P<to>{_WHO}) know\b",
    rf"\b(?P<to>{_WHO}) (?:letter|update)\b(?! (?:from|reviewed|received|dated|says|states|noted))")]
_AND = re.compile(rf"\s*(?:, and|,|and|&|as well as) (?:to )?(?P<to>{_WHO})(?=\W*(?:$|,|and\b|&|[.;]))", re.I)
_NOT_BEFORE = re.compile(r"\b(?:no|not|without|never|don't|skip|hold(?: off)?(?: on)?|declin\w+|refus\w+|received|got|reviewed|per|last|previous|prior|old|brought|already \w+)\s+(?:(?!and\b|but\b)\w+\s+){0,3}$", re.I)
_NOT_AFTER = re.compile(r"^(?:\s+(?!and\b|but\b)[\w']+){0,3}?\s+(?:not (?:needed|necessary|required|indicated)|isn't needed|unnecessary|declined|already|went out|was sent|were sent|has been sent|"
                        r"last (?:visit|time|week|month|year)|previously|reviewed)\b", re.I)
_BY_PATIENT = re.compile(r"\b(?:patient|pt|she|he|they|mother|father|daughter|son|wife|husband|family|you)\s+(?:will|should|to|can|must|may|(?:wants|agrees|plans|is going) to)\s+(?:\w+\s+){0,2}$", re.I)
_BY_US = re.compile(r"\b(?:i|we)(?:'ll| will| can| should| am going to| are going to)?\s+(?:\w+\s+){0,2}$", re.I)
_TAKEN_BACK = re.compile(r"\b(?:no (?:letter|message)s? (?:needed|today|necessary|required|after all)|(?:actually|sorry|never ?mind|scratch that|on second thought),? no (?:letter|message))\b", re.I)


def _sentences(text: str) -> list[str]:
    text = re.sub(r"\b(dr|pt|p\.?c\.?p)\.(?=\s*\w)", lambda m: m[1].replace(".", ""), (text or "").replace("\u2019", "'"), flags=re.I)
    return [re.sub(r"\s+", " ", re.sub(r"\bp\.c\.p\b\.?", "pcp", s, flags=re.I)).strip() for s in re.split(r"(?<=[.;!?])\s+|\n+", text) if s.strip()]


def _who(words: str) -> tuple[str, str]:
    """(key, label): the two doctors a patient's file has a place for, or the doctor as the words name them."""
    if re.search(_REFERRING, words, re.I):
        return "referring", "the referring doctor"
    if re.search(rf"\b{_PRIMARY}\b", words, re.I):
        return "primary care", "primary care"
    label = re.sub(r"\b(?:dr|doctor) (\S+)", lambda m: "Dr. " + m[1][:1].upper() + m[1][1:], re.sub(r"^(?:your|an?|patient's|pt's) ", "the ", words.strip(), flags=re.I), flags=re.I)
    return label.lower()[:120], label[:120]


def _words(t) -> str:
    """As signed. The patient's name was masked before the note was structured."""
    return re.sub(r"\[PATIENT\](?:\s+\[PATIENT\])*", "the patient", trim(str(t or "")))


def asked(text: str | None) -> list[dict]:
    """Every doctor these words want a letter for: {"key", "label", "said", "named"}. `named` = the surname said, if any."""
    text = text or ""
    if _TAKEN_BACK.search(text):
        return []
    out = {}
    for s in _sentences(text):
        for rx in _ASKS:
            for m in rx.finditer(s):
                to, before, tell = m["to"], s[:m.start()], "tell" in m.groupdict()
                if _NOT_BEFORE.search(before) or _NOT_AFTER.match(s[m.end():]) or _BY_PATIENT.search(before) or tell and re.match(r"your\b", to, re.I) and not _BY_US.search(before):
                    continue
                found, at = [to], m.end()
                while more := _AND.match(s, at):
                    found.append(more["to"])
                    at = more.end()
                for w in found:
                    key, label = _who(w)
                    name = re.search(rf"\b{_NAMED}", w, re.I)
                    out.setdefault(key, {"key": key, "label": label, "said": s[:400], "named": name and name[0].split()[-1]})
    return list(out.values())


def only_a_letter(title: str) -> bool:
    """An order that is nothing but the letter ("Letter to primary care"): the letter's own task stands for it."""
    return bool(re.match(rf"\W*(?:(?:send|write|a|the) )*{_LETTER}\b", title, re.I)) and not re.search(r"\brefer\b|\band\b|[;,]", title, re.I) and bool(asked(title))


def _spoken_of(note: str, key: str) -> bool:
    """Does the note say anything about a letter to this doctor, for or against?"""
    return any(re.search(rf"\b(?:{_LETTER}|send|inform|notify|tell|let|cc|write)\b", s, re.I) and any(_who(m[0])[0] == key for m in re.finditer(rf"\b{_WHO}", s, re.I)) for s in _sentences(note))


def wanted(conn, encounter, plan: str | None, follow_up: str | None, orders, transcript: str) -> list[dict]:
    """The letters this note asks for, and one for a referring doctor who has had none: what signing writes unless the physician takes it off."""
    patient = conn.execute("SELECT patient_id, primary_care_name, referring_name FROM patients WHERE patient_id = %s", (encounter["patient_id"],)).fetchone()
    out, before = [], ""
    for text in (plan, follow_up, "\n".join(o.title for o in orders), coverage.physician_words(transcript or "")):      # the first of these that speaks of a letter to somebody decides
        if not _TAKEN_BACK.search(before):
            out += [a for a in asked(text) if not _spoken_of(before, a["key"])]
        before += "\n" + (text or "")
    file = {"primary care": patient["primary_care_name"], "referring": patient["referring_name"]}
    same = lambda name, surname: surname.lower() in re.findall(r"[\w'-]+", (name or "").lower())
    for a in out:
        if a["key"] not in file:      # "letter to Dr. Lee", who is on file as the primary care doctor
            a["key"] = next((k for k, name in file.items() if a["named"] and same(name, a["named"])), a["key"])
    out = list({a["key"]: a for a in reversed(out)}.values())[::-1]
    names = {k: name for k, name in file.items() if name}
    for a in out:                     # another name was said than the one on file: the front desk must look, nothing is filled in
        a["name"] = names.get(a["key"]) if not a["named"] or same(names.get(a["key"]), a["named"]) else None
    ref = names.get("referring")
    if ref and "referring" not in {a["key"] for a in out} and ref.lower() not in {(a["name"] or "").lower() for a in out} and not _TAKEN_BACK.search(before) and not _spoken_of(before, "referring") \
            and not conn.execute("SELECT 1 FROM letters WHERE patient_id = %(p)s AND recipient = 'referring' AND lower(to_name) = lower(%(n)s) UNION ALL SELECT 1 FROM notes n JOIN encounters e "
                                 "USING (encounter_id, clinic_id) WHERE e.patient_id = %(p)s AND n.kind = 'signed' AND n.content->'letters_off' ? lower(%(n)s) LIMIT 1", {"p": patient["patient_id"], "n": ref}).fetchone():
        out.append({"key": "referring", "label": "the referring doctor", "said": None, "named": None, "name": ref})
    return [{"key": a["key"], "label": a["label"], "said": _words(a["said"]) or None, "name": a["name"]} for a in out]


# ---------- the letter ----------

def write(conn, pid, encounter_id, a, corrects=None) -> None:
    """One letter, and the front desk's task to print it."""
    who = a["label"] + (f": {a['name']}" if a["name"] else "")
    why = "The note was corrected after the first letter had gone. Print the corrected one and send it the same way." if corrects else \
        f"The note says: \u201c{a['said']}\u201d" if a["said"] else "This referring doctor is new on the patient's file."
    task = _task(conn, pid, encounter_id, "letter", ("Corrected letter to " if corrects else "Letter to ") + who, None, "frontdesk",
                 detail=why + ("" if a["name"] else " No name on file that fits: ask the patient or the physician, and write it on the letter."))
    conn.execute("INSERT INTO letters (clinic_id, patient_id, encounter_id, task_id, recipient, label, said, corrects, to_name, to_contact) "
                 "VALUES (current_clinic(), %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                 (pid, encounter_id, task, a["key"], a["label"], a["said"], corrects and corrects["letter_id"], a["name"], corrects and corrects["to_contact"]))


def note_corrected(conn, encounter_id) -> None:
    """The signed note was amended. A letter that has not gone shows it by itself; for one that has gone, a corrected letter goes out.
    The letters are locked first: one being recorded as gone at this moment is either refused (it is out of date) or corrected here."""
    rows = conn.execute("SELECT * FROM letters WHERE encounter_id = %s ORDER BY created_at, letter_id FOR UPDATE", (encounter_id,)).fetchall()
    for gone in rows:
        if gone["sent_at"] and not any(r["corrects"] == gone["letter_id"] for r in rows):
            write(conn, gone["patient_id"], encounter_id, {"key": gone["recipient"], "label": gone["label"], "said": gone["said"], "name": gone["to_name"]}, corrects=gone)


EXAM = [("lids", "Lids"), ("conjunctiva", "Conjunctiva"), ("cornea", "Cornea"), ("anterior_chamber", "Anterior chamber"), ("iris", "Iris"), ("lens", "Lens"), ("pupils", "Pupils"), ("visual_fields", "Visual fields"),
        ("vitreous", "Vitreous"), ("optic_nerve", "Optic nerve"), ("macula", "Macula"), ("vessels", "Vessels"), ("periphery", "Periphery")]
EYES = {"OD": "right eye", "OS": "left eye", "OU": "both eyes"}


def compose(conn, letter) -> dict:
    """The letter as it reads now. `version` changes with its words, so a letter printed before a correction cannot be recorded as sent."""
    e = conn.execute("SELECT e.date_of_service, e.chief_complaint, e.signed_at, p.first_name, p.last_name, p.dob, u.full_name AS physician, c.name AS clinic, c.address_line, c.city, c.state, c.zip "
                     "FROM encounters e JOIN patients p USING (patient_id, clinic_id) JOIN users u ON u.user_id = e.provider_id JOIN clinics c ON c.clinic_id = e.clinic_id WHERE e.encounter_id = %s",
                     (letter["encounter_id"],)).fetchone()
    # an answer about billing codes is an amendment too, and nobody else's business
    notes = conn.execute("SELECT note_id, version, kind, content, created_at::date AS day FROM notes WHERE encounter_id = %s AND (kind = 'signed' OR kind = 'amendment' AND NOT content ? 'billing_codes') "
                         "ORDER BY version", (letter["encounter_id"],)).fetchall()
    audit.read(conn, "notes", notes, "note_id")
    given = audit.read(conn, "treatments", conn.execute("SELECT treatment_id, name, eye, drug FROM treatments WHERE encounter_id = %s AND removed_at IS NULL ORDER BY recorded_at, name, eye",
                                                        (letter["encounter_id"],)).fetchall(), "treatment_id")      # as on the chart: a drug the staff filled in since, not one taken off as wrong
    c = next(n for n in notes if n["kind"] == "signed")["content"]
    f = c["findings"]
    of_eye = lambda eye: f", {EYES[eye]}" if eye in EYES else ""
    pair = lambda k, unit="": ", ".join(f"{EYES[x]} {f[f'{k}_{x.lower()}']}{unit}" for x in ("OD", "OS") if f.get(f"{k}_{x.lower()}") not in (None, ""))
    exam = {}
    for k, name in EXAM:
        od, os = _words(f.get(f"{k}_od")), _words(f.get(f"{k}_os"))
        for eye, v in ([("Both eyes", od)] if od == os else [("Right eye", od), ("Left eye", os)]):
            if v:
                exam.setdefault(eye, []).append(f"{name}: {v}")
    listed = c.get("medication_list") or {}
    sections = [("Correction, added after the note was signed", [f"{n['day']}: {_words(n['content'].get('text'))}" for n in notes if n["kind"] == "amendment"]),      # first: it changes how the rest reads
                ("Reason for the visit", [_words(e["chief_complaint"])]),
                ("Assessment", [_words(f.get("assessment_text"))]),
                ("Plan", [_words(f.get("plan_text"))]),
                ("Treatment at this visit", [t["name"] + of_eye(t["eye"]) + (f": {t['drug']}" if t["drug"] else "") for t in given]),
                ("Prescribed at this visit", [m["name"] + of_eye(m["eye"]) + (f": {_words(m['sig'])}" if m["sig"] else "") for m in c.get("medications") or []]),
                ("Stopped at this visit", [m["was"] + of_eye(m["eye"]) for m in listed.get("stopped") or []]),
                ("Next visit", [x for x in [_words(c.get("follow_up"))] if x not in _words(f.get("plan_text"))]),
                ("Vision and eye pressure", [f"{label}: {v}" for label, v in (("Vision without correction", pair("va_sc")), ("Vision with correction", pair("va_cc")), ("Eye pressure", pair("iop", " mmHg"))) if v]),
                ("Examination", [f"{eye}: {'; '.join(exam[eye])}" for eye in ("Both eyes", "Right eye", "Left eye") if eye in exam] + ([f"Eye movements: {_words(f['eom'])}"] if f.get("eom") else []))]
    place = " ".join(x for x in (e["city"] and e["city"] + ",", e["state"], e["zip"]) if x)
    out = {"clinic": e["clinic"], "clinic_address": ", ".join(x for x in (e["address_line"], place) if x), "date": str(db.today(conn)),
            "patient": f"{e['first_name']} {e['last_name']}", "dob": str(e["dob"]), "visit": str(e["date_of_service"]), "physician": e["physician"],
            "signed_on": str(conn.execute("SELECT %s::timestamptz::date AS d", (e["signed_at"],)).fetchone()["d"]),
            "sections": [{"title": t, "lines": [x for x in lines if x]} for t, lines in sections if any(lines)]}
    return {**out, "version": hashlib.sha256(repr({**out, "date": None}).encode()).hexdigest()[:16]}


ROWS = ("SELECT l.*, t.status AS task_status, t.resolution, u.full_name AS sent_by_name, p.primary_care_name, p.primary_care_contact, p.referring_name, p.referring_contact, "
        "(SELECT g.sent_at::date FROM letters g WHERE g.letter_id = l.corrects) AS corrects_sent_on FROM letters l JOIN tasks t USING (task_id) JOIN patients p ON p.patient_id = l.patient_id "
        "LEFT JOIN users u ON u.user_id = l.sent_by ")


def of_visit(conn, encounter_id) -> list[dict]:
    """For the signed visit: which letters there are and what became of them."""
    rows = conn.execute("SELECT l.letter_id, l.label, l.to_name, l.how, l.sent_at::date AS sent_on, l.corrects, t.status AS task_status, t.resolution FROM letters l JOIN tasks t USING (task_id) "
                        "WHERE l.encounter_id = %s ORDER BY l.created_at, l.letter_id", (encounter_id,)).fetchall()
    return audit.read(conn, "letters", rows, "letter_id")


@app.get("/letters/{letter_id}", dependencies=[Depends(auth.require_role(*FRONT))])
def get_letter(letter_id: UUID, conn=conn_for):
    """The letter to print. One that has gone reads as it went, whatever changed since."""
    r = conn.execute(ROWS + "WHERE l.letter_id = %s", (letter_id,)).fetchone()
    if not r:
        raise HTTPException(404, "letter not found")
    audit.read(conn, "letters", [r], "letter_id")
    audit.read(conn, "patients", [r], "patient_id")
    file = {k: r.pop(k) for k in ("primary_care_name", "primary_care_contact", "referring_name", "referring_contact")}
    if not r["sent_at"] and r["recipient"] in ("primary care", "referring"):      # what the front desk has written on the patient's file since
        name, contact = (file[f"{r['recipient'].replace(' ', '_')}_{x}"] for x in ("name", "contact"))
        if r["to_name"] is None and r["said"] and (n := asked(r["said"])) and any(a["key"] == r["recipient"] and a["named"] and a["named"].lower() not in (name or "").lower() for a in n):
            name = contact = None                                                 # the plan names somebody else
        r["to_name"], r["to_contact"] = name or r["to_name"], (contact if name else None) or r["to_contact"]
    return {**r, "content": r["content"] or compose(conn, r)}


class Gone(BaseModel):
    model_config = ConfigDict(extra="forbid")
    how: Literal["mailed", "faxed", "given to the patient", "sent another way"]
    to_name: required_text(2, 200)
    to_contact: str | None = Field(None, max_length=300)
    version: str = Field(max_length=16)   # content.version of the letter that was printed


@app.post("/letters/{letter_id}/sent")
def letter_sent(letter_id: UUID, body: Gone, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """The printed letter has gone: how, to whom and what it said stay on file, and the front desk's task is closed."""
    r = conn.execute("SELECT * FROM letters WHERE letter_id = %s FOR UPDATE", (letter_id,)).fetchone()
    if not r:
        raise HTTPException(404, "letter not found")
    if r["sent_at"]:
        raise HTTPException(409, "this letter has already been recorded as gone")
    contact = trim(body.to_contact or "") or None
    if "\0" in (contact or ""):
        raise HTTPException(422, "the address contains a character that cannot be stored")
    if body.how in ("mailed", "faxed") and not contact:
        raise HTTPException(422, "write the address or fax number it went to")
    content = compose(conn, r)
    if content["version"] != body.version:
        raise HTTPException(409, "the physician corrected the note after this letter was opened: print it again")
    if not conn.execute("UPDATE tasks SET status = 'done', done_at = now(), done_by = %s, resolution = %s WHERE task_id = %s AND status = 'open' RETURNING 1",
                        (user["sub"], f"{body.how[0].upper()}{body.how[1:]}: {body.to_name}" + (f", {contact}" if contact else ""), r["task_id"])).fetchone():
        raise HTTPException(409, "this letter was closed as not sent")
    conn.execute("UPDATE letters SET sent_at = now(), sent_by = %s, how = %s, to_name = %s, to_contact = %s, content = %s WHERE letter_id = %s",
                 (user["sub"], body.how, body.to_name, contact, Jsonb(content), letter_id))
    if r["recipient"] in ("primary care", "referring"):      # typed on the letter: next time it is on file. What is on file is changed on the patient's page only.
        col = r["recipient"].replace(" ", "_")
        conn.execute(f"UPDATE patients SET {col}_name = %s, {col}_contact = %s WHERE patient_id = %s AND {col}_name IS NULL", (body.to_name, contact, r["patient_id"]))
        conn.execute(f"UPDATE patients SET {col}_contact = %s WHERE patient_id = %s AND lower({col}_name) = lower(%s) AND {col}_contact IS NULL AND %s::text IS NOT NULL",
                     (contact, r["patient_id"], body.to_name, contact))
    return {"status": "sent"}
