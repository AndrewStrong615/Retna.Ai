"""Letters to other doctors, written from the signed note (migration 039).

"Letter to primary care" in a plan used to do nothing: no letter, no task, no question. Now signing writes it: when the note asks for a letter (or the
dictation, if the note says nothing about letters), and once for a referring doctor who is new on the patient's file. The signing window names each letter and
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
# Every letter found is a line in the signing window, so a wrong one costs a press; one that is missed is gone without a trace. What sounds like a letter but
# hangs on a condition ("if the A1c is over 9") is a line too, left off until the physician puts it on.

_NAMED = (r"(?:dr|doctor) (?!(?:dr|to|about|that|and|for|with|know|who|in|on|today|at|is|the|or|if|will|should|a|an|od|os|ou)\b)(?:(?:de|la|van|von|der|den|del|al|el|st) )*[a-z][\w-]*(?:'(?!s\b)\w+)?"
          r"(?:(?-i: (?!(?:OD|OS|OU|OCT|MD|DO|A1c|Return|RTC|Follow|Continue|Monitor|Plan|Also|Letter|Send)\b)(?:de |la |van |von |der )*[A-Z][\w'-]*)){0,2}")
_PRIMARY = (r"(?:pcp|primary(?: care)?(?: (?:doctor|dr|physician|provider|team|clinic|office))?|family (?:doctor|physician|medicine|practice|practitioner)|general practitioner|"
            r"gp|internist|(?:regular|medical) doctor)")
_REFERRING = (r"(?:referring (?:\w+ )?(?:doctor|dr|physician|provider|optometrist|ophthalmologist|clinic|office|od|md)|referring(?=\W*$|[.,;]| and\b)|(?:doctor|optometrist|physician) who (?:referred|sent) "
              r"(?:her|him|them|the patient))")
_OTHER = (r"(?:(?:\w+ )?(?:endocrinolog|cardiolog|rheumatolog|neurolog|nephrolog|oncolog|dermatolog|pulmonolog|hematolog|gyn[ae]?ecolog|urolog)(?:ist|y)|allergist|p[ae]?ediatrician|psychiatrist|"
          r"obstetrician|optometrist|ophthalmologist|(?:\w+ )?(?:surgeon|specialist)|(?:diabetes|eye|kidney|heart|other|outside) (?:doctor|clinic|team)|(?:np|nurse practitioner|pa)(?-i:(?: [A-Z][\w-]+){1,2})?|"
          r"(?<=(?:.her|.his) )(?:own )?(?:doctor|physician|provider)|(?<=their )(?:own )?(?:doctor|physician|provider))")
_OF = r"(?:(?:both|the|her|his|their|your|a|an|patient's|pt's) )*"
_END = r"\b(?!'s\b(?! (?:office|clinic|team|practice)))"
_WHO = rf"{_OF}(?:(?:{_REFERRING}|{_PRIMARY}|{_OTHER}){_END}(?:,? {_NAMED}{_END})?|{_NAMED}{_END}(?:, (?:{_OTHER}|{_PRIMARY})\b)?)"
_W = r"(?!(?:from|to|no|not|if|because|was|were|been)\b)[\w'/-]+"                      # a word between "letter" and "to"
_LETTER = r"(?:letters?|messages?|notes?|reports?|cop(?:y|ies)|summary|update|findings|results|fax|e-?mail)"
_PAPER = rf"(?:{_LETTER}|this|it|everything|photos?|pictures?|images?|octs?|scans?|fields?|records|labs?|chart)"
_TELL = r"(?:inform|notify|update|tell|alert|message|write(?: to)?|fax|e-?mail|cc:?|copy)"
_ASKS = [re.compile(p, re.I) for p in (
    rf"\b(?P<noun>{_LETTER}) (?:{_W} ){{0,6}}?(?:(?:is |are |will be |to be |to )?(?:sent |go )?to|for) (?P<to>{_WHO})",
    rf"\bsend (?P<to>{_WHO}) (?:an?|the|this|our) (?:\w+ )?{_LETTER}\b",
    rf"\b(?:fax|mail|forward) to (?P<to>{_WHO})",
    rf"\b(?:send|fax|mail|forward) (?:{_W} ){{0,5}}?{_PAPER} (?:{_W} ){{0,5}}?to (?P<to>{_WHO})",
    rf"\b(?P<tell>{_TELL})(?: to)? (?P<to>{_WHO})",
    rf"\b(?P<tell>let) (?P<to>{_WHO}) know\b",
    rf"\b(?P<to>{_WHO}) (?:letter|update)\b(?! (?:from|reviewed|received|dated|says|states|noted))")]
_AND = re.compile(rf"\s*(?:, and|,|and|&|as well as) (?:to )?(?P<to>{_WHO})(?=\W*(?:$|,|and\b|&|[.;]|about\b|re\b|regarding\b))", re.I)
_NO = r"(?:no|without|skip|don't|do not|doesn't|does not|not|never|hold(?: off)?(?: on)?|declin\w+|refus\w+)"
_NOT_BEFORE = re.compile(rf"\b{_NO}(?: (?:need|needs|necessary|required|have|want|wants|to|for|send|write|a|an|the|any|further|more|new|formal|separate|another|on|with|sending|writing|this|time|today|going|plan|planning))*\s*$", re.I)
_NOT_AFTER = re.compile(r"^\W*(?:(?:today|this time|at this time|is|are)\W+)*(?:never ?mind|scratch that|cancel that|forget (?:it|that)|no wait\W+(?:not|no|never)|not? (?:needed|necessary|required|indicated)|isn't needed|unnecessary|declined)\b", re.I)
_NONE = re.compile(rf"\b{_NO} (?:(?:need|to|for|send|write|a|any|other|more|further) )*(?:letters?|messages?)\b(?! (?:(?:is |are )?(?:needed |necessary |required )?(?:to|for)|from)\b)", re.I)
_OVER = re.compile(r"\b(?:sent|mailed|faxed|wrote|received|got|reviewed|per|last|previous|prior|old|brought|has|have|according to|already \w+)\s+(?:(?!and\b|but\b|will\b)\w+\s+){0,3}$", re.I)      # history, not a request
_OVER_AFTER = re.compile(r"^(?:\s+(?!and\b|but\b)[\w']+){0,3}?\s+(?:already|went out|was sent|were sent|has been sent|last (?:visit|time|week|month|year)|in (?:january|february|march|april|may|june|july|august|"
                         r"september|october|november|december)|previously|reviewed)\b", re.I)
_PATIENT = r"(?:patient|pt|she|he|they|mother|father|daughter|son|wife|husband|family|you|her|him|them)"
_BY_PATIENT = re.compile(rf"\b{_PATIENT}(?:'s)?(?: \w+)? (?:will|should|to|can|must|may|(?:wants|agrees|plans|is going) to) (?:\w+ ){{0,2}}$", re.I)
_TOLD = re.compile(rf"\b(?:{_PATIENT}(?:'ll|'s)?|advis\w+|instruct\w+|counsel\w+|encourag\w+|urg\w+|remind\w+|ask(?:ed)?|told|recommend\w*|have|tell)\b(?! (?:and|then) (?:i|we)\b)", re.I)
_CLAUSE = re.compile(r"[,;:]| (?:and|then|so|but) (?=(?:i|we|will|i'll|we'll|then|let's|please)\b)", re.I)
_MAYBE = re.compile(r"\b(?:if|consider(?:ing)?|might|may|maybe|possibly|perhaps)\b(?! (?:not )?already)", re.I)
_MAYBE_AFTER = re.compile(r"^\W*(?:today )?(?:if|when|once|after|as needed|unless|only)\b", re.I)
_INSTEAD = re.compile(rf"^\W*(?:sorry|actually|i mean|i meant|correction|rather|no|no wait|make (?:that|it))\b(?:\W+(?:sorry|actually|i meant?|no|wait|make (?:that|it)|a letter|letter))*\W+(?:to )?(?P<to>{_WHO})", re.I)
_TITLE = re.compile(r"\b(?:dr|doctor|m\.?d|d\.?o|o\.?d|ph\.?d|np|pa|c|facs|mrs?|ms|prof)\b\.?", re.I)
_NOBODY = re.compile(r"^\W*(?:self|none|no|n/?a|unknown|not known|walk.?in|friend|family|insurance|google|internet|website|online|patient)\b", re.I)


def _sentences(text: str) -> list[str]:
    text = re.sub(r"\b(dr|pt|p\.?c\.?p|re)\.(?=\s*\w)", lambda m: m[1].replace(".", ""), (text or "").replace("\u2019", "'"), flags=re.I)
    text = re.sub(r"(?<=[Dd]r )([A-Z])\.(?=\s*[A-Z])", r"\1", text)
    text = re.sub(r"\bp\.c\.p\b\.?", "pcp", re.sub(r"[, ]*\b(?:uh|um|uhm|erm)\b,?", "", text, flags=re.I), flags=re.I)
    return [re.sub(r"\s+", " ", s).strip() for s in re.split(r"(?<=[.;!?])\s+|\n+", text) if s.strip()]


def _parts(name: str | None) -> list[str]:
    return re.findall(r"[^\W\d_][\w'-]*", _TITLE.sub(" ", (name or "").split(",")[0]).lower())


def same_doctor(a: str | None, b: str | None) -> bool:
    """The same surname, and no two different first names. "Dr. Ann Lee" is "Dr. Lee" and "A. Lee MD", never "Dr. Ann Gomez" or "Dr. Bob Lee"."""
    x, y = _parts(a), _parts(b)
    return bool(x and y) and x[-1] == y[-1] and (len(x) < 2 or len(y) < 2 or x[0] == y[0] or 1 in (len(x[0]), len(y[0])) and x[0][0] == y[0][0])


def _who(words: str) -> dict:
    """One doctor: `key` is the same for every way the same one is named; the two the patient's file has a place for are 'primary care' and 'referring'."""
    name = re.search(_NAMED, words, re.I)
    name = name and "Dr. " + " ".join(w[:1].upper() + w[1:] for w in name[0].split()[1:])
    if re.search(_REFERRING, words, re.I):
        return {"key": "referring", "label": "the referring doctor", "named": name}
    if re.search(rf"\b{_PRIMARY}\b", words, re.I) and not re.match(rf"{_OF}{_NAMED}", words, re.I):
        return {"key": "primary care", "label": "primary care", "named": name}
    if name:
        return {"key": "dr. " + _parts(name)[-1][:110], "label": name[:120], "named": name}
    label = re.sub(r"^(?:both|your|an?|patient's|pt's) ", "the ", words.strip(), flags=re.I)
    return {"key": re.sub(rf"^{_OF}", "", words.strip(), flags=re.I).lower()[:120], "label": label[:120], "named": None}


def read(text: str | None) -> tuple[list[dict], set[str]]:
    """What these words say about letters: the ones they want ({"key", "label", "named", "said", "off"}; `off` = only under a condition), and the doctors who
    are to get none ('*' = nobody)."""
    want, no = {}, set()
    for s in _sentences(text):
        if _NONE.search(s):
            no.add("*")
        for rx in _ASKS:
            for m in rx.finditer(s):
                before, after, tell = s[:m.start()], s[m.end():], "tell" in m.groupdict()
                found, at = [m["to"]], m.end()
                while more := _AND.match(s, at):
                    found.append(more["to"])
                    at = more.end()
                if _NOT_BEFORE.search(before) or _NOT_AFTER.match(s[at:]):
                    no |= {_who(w)["key"] for w in found}
                    continue
                own = _CLAUSE.split(before)[-1]                          # "discussed with the patient, will notify PCP": that is us
                if _OVER.search(before) or _OVER_AFTER.match(after) or _BY_PATIENT.search(before) or tell and _TOLD.search(own) or tell and re.match(r"your\b", m["to"], re.I) and not re.search(r"\b(?:i|we)\b", own, re.I):
                    continue
                if m.groupdict().get("noun", "").lower() == "report" and not own.strip() and re.search(r"\b(?:if|immediately|right away|asap|for)\b", s, re.I):
                    continue                                             # "report to Dr. Lee if ..." is said to the patient
                if other := _INSTEAD.match(s[at:]):
                    no |= {_who(w)["key"] for w in found}
                    found = [other["to"]]
                off = bool(_MAYBE.search(before) or _MAYBE_AFTER.match(s[at:]))
                for w in found:
                    d = _who(w)
                    if d["key"] not in want or want[d["key"]]["off"]:
                        want[d["key"]] = {**d, "said": s[:400], "off": off}
    return [d for k, d in want.items() if k not in no], no


def asked(text: str | None) -> list[dict]:
    return read(text)[0]


def only_a_letter(title: str) -> bool:
    """An order that is nothing but the letter ("Letter to primary care", "Notify PCP of findings"): the letter's own task stands for it. One that also wants a scan sent, or anything else, stays an order."""
    title = (_sentences(title) or [""])[0]
    for rx in _ASKS:
        if m := rx.search(title):
            at = m.end()
            while more := _AND.match(title, at):
                at = more.end()
            if re.fullmatch(r"\W*(?:(?:please|send|write|dictate|a|an|the)\W+)*", title[:m.start()], re.I) and re.fullmatch(r"\W*(?:(?:about|regarding|re|of|for|on)\b[^,;]*)?\W*", title[at:], re.I):
                return not re.search(r"\b(?:refer\w*|octs?|scans?|photos?|pictures?|images?|fields?|labs?|records|chart|and (?:order|repeat|book|call|get))\b", title, re.I) and bool(asked(title))
    return False


def _words(t) -> str:
    """As signed. The patient's name was masked before the note was structured."""
    return re.sub(r"\[PATIENT\](?:\s+\[PATIENT\])*", "the patient", trim(str(t or "")))


def _addressed(conn, patient_id, some: list[dict]) -> list[dict]:
    """Each doctor once, with the `name` the letter gets: the one on file, or the one that was said if that is somebody else."""
    p = conn.execute("SELECT primary_care_name, referring_name FROM patients WHERE patient_id = %s", (patient_id,)).fetchone()
    file, out = {"primary care": p["primary_care_name"], "referring": p["referring_name"]}, {}
    for a in some:
        key = a["key"] if a["key"] in file else next((k for k, name in file.items() if a["named"] and same_doctor(name, a["named"])), a["key"])       # "letter to Dr. Lee", who is on file
        name = file.get(key) if file.get(key) and (not a["named"] or same_doctor(file[key], a["named"])) else a["named"]
        if key not in out and not any(name and same_doctor(name, b["name"]) for b in out.values()):
            out[key] = {**a, "key": key, "name": name}
    return list(out.values())


def wanted(conn, encounter, plan: str | None, follow_up: str | None, orders, draft) -> list[dict]:
    """The letters signing writes unless the physician takes them off (`off`: only if the physician puts them on). `why`: 'note' (it asks for the letter, `said`), 'dictation' (only
    the dictation does; no quote, those words were not signed) or 'new' (a referring doctor on file who has had none). `draft` = the newest AI draft: its transcript (masked) and content."""
    pid = encounter["patient_id"]
    out, no = read("\n".join([plan or "", follow_up or "", *(o.title for o in orders)]))
    if "*" in no:
        return []
    speaks = bool(out or no)
    out = [{**a, "why": "note"} for a in out]
    c = draft["content"]
    drafted = {a["key"] for a in asked("\n".join([str((c.get("findings") or {}).get("plan_text") or ""), str(c.get("follow_up") or ""), *(str(o.get("title") or "") for o in c.get("orders") or [])]))}
    for a in asked(coverage.physician_words(draft["transcript"] or "")):      # the note names other doctors, or the physician took the words out of it: only offered
        if a["key"] not in no and a["key"] not in {x["key"] for x in out}:
            out.append({**a, "said": None, "off": a["off"] or speaks or a["key"] in drafted, "why": "dictation"})
    out = _addressed(conn, pid, out)
    ref = conn.execute("SELECT referring_name AS name FROM patients WHERE patient_id = %s", (pid,)).fetchone()["name"]
    if ref and not _NOBODY.match(ref) and "referring" not in no and not any(a["key"] == "referring" or same_doctor(a["name"], ref) or (a["name"] or "").lower() == ref.lower() for a in out):
        had = conn.execute("SELECT to_name AS name FROM letters WHERE patient_id = %(p)s AND recipient = 'referring' UNION ALL SELECT jsonb_array_elements_text(n.content->'letters_off') FROM notes n "
                           "JOIN encounters e USING (encounter_id, clinic_id) WHERE e.patient_id = %(p)s AND n.kind = 'signed'", {"p": pid}).fetchall()
        if not any(h["name"] is None or h["name"].lower() == ref.lower() or same_doctor(h["name"], ref) for h in had):
            out.append({"key": "referring", "label": "the referring doctor", "named": None, "said": None, "off": False, "why": "new", "name": ref})
    return [{"key": a["key"], "label": a["label"], "said": _words(a["said"]) or None, "name": a["name"], "named": a["named"], "off": a["off"], "why": a["why"]} for a in out]


# ---------- the letter ----------

WHY = {"new": "This referring doctor is new on the patient's file.", "dictation": "The physician asked for it when dictating the visit."}


def write(conn, pid, encounter_id, a, corrects=None) -> None:
    """One letter, and the front desk's task to print it. `to_name` stays empty while it is simply the primary care doctor on file: that name is looked up when the letter is opened."""
    who = a["label"] + (f": {a['name']}" if a["name"] and a["name"] != a["label"] else "")
    why = "The note or the chart was corrected after the first letter had gone. Print the corrected one and send it the same way." if corrects else \
        f"The note says: \u201c{a['said']}\u201d" if a["said"] else WHY[a["why"]]
    task = _task(conn, pid, encounter_id, "letter", ("Corrected letter to " if corrects else "Letter to ") + who, None, "frontdesk",
                 detail=why + ("" if a["name"] else " No name on file: ask the patient or the physician, and write it on the letter."))
    conn.execute("INSERT INTO letters (clinic_id, patient_id, encounter_id, task_id, recipient, label, said, corrects, to_name, to_contact) "
                 "VALUES (current_clinic(), %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                 (pid, encounter_id, task, a["key"], a["label"], a["said"], corrects and corrects["letter_id"],
                  a["name"] if corrects or a["key"] != "primary care" else a["named"], corrects and corrects["to_contact"]))


def note_corrected(conn, encounter_id, text: str = "") -> None:
    """The signed note was amended (`text`), or a treatment of it was taken off the chart as wrong. A letter that has not gone shows it by itself; for one that has gone, a
    corrected letter goes out. The letters are locked first: one being recorded as gone at this moment is either refused (it is out of date) or corrected here.
    An amendment can also ask for a letter to somebody who has none yet."""
    rows = conn.execute("SELECT * FROM letters WHERE encounter_id = %s ORDER BY created_at, letter_id FOR UPDATE", (encounter_id,)).fetchall()
    for gone in rows:
        if gone["sent_at"] and not any(r["corrects"] == gone["letter_id"] for r in rows):
            write(conn, gone["patient_id"], encounter_id, {"key": gone["recipient"], "label": gone["label"], "said": gone["said"], "name": gone["to_name"]}, corrects=gone)
    if new := [a for a in asked(text) if not a["off"]]:
        pid = conn.execute("SELECT patient_id FROM encounters WHERE encounter_id = %s", (encounter_id,)).fetchone()["patient_id"]
        for a in _addressed(conn, pid, new):
            if a["key"] not in {r["recipient"] for r in rows}:
                write(conn, pid, encounter_id, a)


EXAM = [("lids", "Lids"), ("conjunctiva", "Conjunctiva"), ("cornea", "Cornea"), ("anterior_chamber", "Anterior chamber"), ("iris", "Iris"), ("lens", "Lens"), ("pupils", "Pupils"), ("visual_fields", "Visual fields"),
        ("vitreous", "Vitreous"), ("optic_nerve", "Optic nerve"), ("macula", "Macula"), ("vessels", "Vessels"), ("periphery", "Periphery")]
EYES = {"OD": "right eye", "OS": "left eye", "OU": "both eyes"}


def compose(conn, letter) -> dict:
    """The letter as it reads now. `version` changes with its words, so a letter printed before a correction cannot be recorded as sent."""
    e = conn.execute("SELECT e.date_of_service, e.signed_at, p.first_name, p.last_name, p.dob, u.full_name AS physician, c.name AS clinic, c.address_line, c.city, c.state, c.zip "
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
    corrected = [str(n["day"]) for n in notes if n["kind"] == "amendment"]
    return {**out, "corrected": corrected[-1] if corrected else None, "version": hashlib.sha256(repr({**out, "date": None}).encode()).hexdigest()[:16]}


ROWS = ("SELECT l.*, t.status AS task_status, t.resolution, u.full_name AS sent_by_name, p.primary_care_name, p.primary_care_contact, p.referring_name, p.referring_contact, "
        "(SELECT g.sent_at::date FROM letters g WHERE g.letter_id = l.corrects) AS corrects_sent_on FROM letters l JOIN tasks t USING (task_id) JOIN patients p ON p.patient_id = l.patient_id "
        "LEFT JOIN users u ON u.user_id = l.sent_by ")


def _to_whom(r: dict) -> dict:
    """An open letter goes to the doctor on the patient's file as it reads now (name and address together, never one doctor's name with another's address), unless the note named
    somebody else. A corrected one goes where the first one went."""
    file = {"primary care": (r.pop("primary_care_name"), r.pop("primary_care_contact")), "referring": (r.pop("referring_name"), r.pop("referring_contact"))}
    name, contact = file.get(r["recipient"], (None, None))
    if not r["sent_at"] and not r["corrects"] and name and (r["to_name"] is None or same_doctor(name, r["to_name"]) or name.lower() == r["to_name"].lower()):
        r["to_name"], r["to_contact"] = name, contact
    return r


def of_visit(conn, encounter_id) -> list[dict]:
    """For the signed visit: which letters there are and what became of them."""
    rows = [_to_whom(r) for r in conn.execute(ROWS + "WHERE l.encounter_id = %s ORDER BY l.created_at, l.letter_id", (encounter_id,)).fetchall()]
    audit.read(conn, "letters", rows, "letter_id")
    return [{**{k: r[k] for k in ("letter_id", "label", "to_name", "how", "corrects", "task_status", "resolution")}, "sent_on": r["sent_at"] and str(r["sent_at"].date())} for r in rows]


@app.get("/letters/{letter_id}", dependencies=[Depends(auth.require_role(*FRONT))])
def get_letter(letter_id: UUID, conn=conn_for):
    """The letter to print. One that has gone reads as it went, whatever changed since."""
    r = conn.execute(ROWS + "WHERE l.letter_id = %s", (letter_id,)).fetchone()
    if not r:
        raise HTTPException(404, "letter not found")
    audit.read(conn, "letters", [r], "letter_id")
    audit.read(conn, "patients", [r], "patient_id")
    return {**_to_whom(r), "content": r["content"] or compose(conn, r)}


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
        raise HTTPException(409, "this letter has changed since it was opened (the note was corrected, or something was filled in on the chart): print it again")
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
