"""A doctor's own plans (migration 060): "Save this plan as my dry eye plan", and at another visit "my dry eye plan".

What is kept is the ROWS of a finished note, because a plan read again from its words is mostly a question: its prescriptions, orders, return visit and the sentences of
its plan. One card shows them, one press files the ticked ones as the physician's own entries, the way of told.py (`token`: the row itself travels in `told`).

  GET  /own-plans                         this doctor's plans, names and rows
  POST /encounters/{id}/keep-plan         what of the note on the screen would be kept, and what not and why. Stores nothing
  POST /own-plans                         keep these rows under this name
  POST /own-plans/{id}/rename | /remove
  POST /encounters/{id}/use-plan          the rows of one plan beside THIS patient's chart, note and dictation. Stores nothing

Rules
- Nothing exists until the doctor saves one, and nobody else sees it. It is never offered by itself and never chosen from a diagnosis: only its name brings it.
- No eye is kept. Rows that have one ask for it once. No treatment, injection, laser, operation, refill or billing code is ever in a plan.
- No patient gets into a plan: a row with a name of this patient (former ones too), a date, a number of theirs, or a word about one person ("her daughter") is left out and
  named with the reason, when it is shown and again when it is saved (`why_not`).
- Not offered at the next patient: what stands in the note already or is like something in it, a drug that is on the medication list, a drug a label rules out for this chart.
- What was dictated today about the same thing wins: that row is shown with the sentence, and is not ticked.
"""
import json
import re
from typing import Literal
from uuid import UUID

import psycopg
from fastapi import Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import audit, auth, deid, drug_check, order_eye, own_words, plan_lines, returns, scribe
from . import scribe_review as sr
from . import told
from .main import _latest_draft, _own_open_encounter, app, chart_lists, conn_for

I = re.I
MOST, LONG = 12, 250          # rows of one plan, characters of one


class Row(BaseModel):
    model_config = ConfigDict(extra="forbid")
    list: Literal["medications", "orders", "follow_up", "plan"]
    kind: Literal["imaging", "referral", "test"] | None = None
    title: str | None = Field(None, min_length=2, max_length=LONG)
    name: str | None = Field(None, min_length=2, max_length=LONG)
    sig: str | None = Field(None, max_length=LONG)
    text: str | None = Field(None, min_length=2, max_length=LONG)
    eyed: bool = False

    @model_validator(mode="after")
    def whole(self):
        need = {"medications": {"name", "sig"}, "orders": {"kind", "title"}}.get(self.list, {"text"})
        if {k for k in ("kind", "title", "name", "sig", "text") if getattr(self, k) is not None} != need or self.eyed and "text" in need:
            raise ValueError("a row of a plan is one prescription, order, return visit or sentence")
        return self

    def kept(self) -> dict:
        return self.model_dump(exclude_none=True, exclude_defaults=True)

    def line(self, eye: str | None) -> dict:
        """As a row of a note (told.py)."""
        r = {k: v for k, v in self.model_dump(exclude_none=True).items() if k != "eyed"}
        return r if self.text is not None else {**r, "eye": (eye or "NA") if self.eyed else "NA"}


def token(name: str, line: dict) -> str:
    """The entry in `told` that says: the physician pressed exactly this row of their own plan."""
    return json.dumps({"own_plan": name, **line}, ensure_ascii=False)


_NOTHING = scribe.Billing(visit_code=scribe.Code(code="92012", description="", modifiers=[]), procedures=[], diagnostics=[], icd10_codes=[], ncci_flags=[])


def label(line: dict) -> str:
    return f"Return visit: {line['text']}" if line["list"] == "follow_up" else told.label(line)


# ---------- what may be kept ----------
_LEAD = re.compile(r"^(?:(?:my|the|a|an|our|own|usual|regular|standard|normal|new)\s+)+", I)
_TAIL = re.compile(r"(?:(?:^|\s+)(?:plan|set|protocol|template))+$", I)
_NAMED = re.compile(r"[\w][\w '’&/+().,-]*", re.UNICODE)
_BOTH = re.compile(r"[,;]?\s*\b(?:(?:in|to|for|on|of)\s+)?(?:both|each) eyes?\b", I)
_SEE = re.compile(r"\b(see|bring|have|get|recheck|dilate)\s+(?:her|him)\b", I)
# one person: said of this patient, true of no other one
_PERSON = re.compile(r"\b(?:she|he|her|hers|him|his|herself|himself|mr|mrs|ms|miss|wife|husband|spouse|partner|daughters?|sons?|mother|father|mom|mum|dad|parents?|sister|brother|family|children|grand\w+|aunt|uncle|cousin|niece|nephew|friend|neighbou?r|caregiver|"
                     r"years?[ -]old|y/?o|husband's|wife's)\b", I)
_COUNT = re.compile(r"\b\d+(?:[.,/-]\d+)*\s*(?:-?\s*(?:to|or)\s*\d+\s*)?(?:x|times?|drops?|gtts?|minutes?|mins?|hours?|hrs?|days?|weeks?|wks?|months?|mos?|years?|yrs?|seconds?|secs?|%|percent|mg|mcg|ml|cc|units?|iu|grams?|g)(?!\w)|\bomega[- ]?3s?\b|\b20[ /-]20[ /-]20\b|\bspf \d+|\b(?:q|every )\d+\b", I)
_MONTH = re.compile(r"\b(?:january|february|march|april|june|july|august|september|october|november|december|(?:mon|tues|wednes|thurs|fri|satur|sun)day|(?:on|in|until|by|of) may|today|tomorrow|tonight|yesterday|christmas|thanksgiving)\b", I)


# advice that holds for anybody: such a sentence is ticked when a plan is saved, any other one is only shown
_ADVICE = re.compile(r"\b(?:compress\w*|scrubs?|lid hygiene|amsler|sunglasses|shield|humidifier|omega[- ]?3s?|blink\w*|screen breaks?|20[ /-]20[ /-]20|(?:no|avoid) (?:eye rubbing|rubbing|contact lens\w*|heavy lifting|makeup|swimming)|warnings?|precautions|handout|sooner (?:if|with)|if (?:worse|not better))\b", I)
# what was found or done today, or what this patient has: false at the next one
_TODAY = re.compile(r"\b(?:performed|removed|taken|injected|completed|placed|done|inserted|obtained|dilated|tolerated|complications?|measured|was|were|has|had|have been|today's|spots|new glasses|glasses prescription)\b", I)
_HISTORY = re.compile(r"\b(?:asthma|copd|allerg(?:y|ic|ies)|heart (?:block|failure|disease)|diabet\w*|pregnan\w*|kidney|renal|a1c|blood (?:pressure|sugar)|sugars?|stable|unchanged|improv\w+|worsen(?:ed|ing)|resolved|healed|controlled|at (?:target|goal))\b", I)
_PRN = re.compile(r"\b(?:(?:as|if|when) needed|prn)\b", I)
_NO_SIDE = re.compile(r"\b(?:dry|red|pink|lazy|watery|itchy) eyes?\b|\b(?:the |your )?eyes\b(?! (?:reversed|swapped|switched))", I)


def cleaned(name: str) -> str:
    """"my usual dry eye plan" -> "dry eye"."""
    t = " ".join((name or "").split()).strip(" .,;:“”\"'")
    return _TAIL.sub("", _LEAD.sub("", t)).strip()


def _words_of(e) -> set[str]:
    """Every word of the patient's names, former ones too."""
    return {w for w in re.findall(r"[^\W\d_]+", f"{e['first_name']} {e['last_name']}".casefold()) if len(w) > 1}


def about_patient(text: str, e) -> str | None:
    """Why these words may say who the patient is."""
    if hit := next((w for w in re.findall(r"[^\W\d_]+", text) if w.casefold() in _words_of(e)), None):
        return f"“{hit}” is a name of this patient"
    if "[" in text or deid.mask(text, e["first_name"], e["last_name"], e["dob"]) != text:
        return "it holds a name, a date or a number of one person"
    if m := _PERSON.search(text):
        return f"“{m[0]}” is about one person"
    return None


def why_not(r: Row, e) -> str | None:
    """Why this row is not kept. None: it may be."""
    text = " ".join(x for x in (r.title, r.name, r.sig, r.text) if x)
    if why := about_patient(text, e):
        return why
    if m := _MONTH.search(text):
        return f"“{m[0]}” is a day"
    if order_eye._EYEISH.search(order_eye._NO_SIDE.sub(" ", _NO_SIDE.sub(" ", text))) or r.list == "medications" and re.search(r"\bo[dsu]\b", r.sig, I):
        return "it names an eye in its words"
    if r.list in ("orders", "plan", "follow_up") and (told._CARED.search(text) or re.search(r"\binject|\bimplant|\bplugs?\b", text, I)):
        return "treatments are ordered for one patient at a time"
    if r.list in ("plan", "follow_up") and re.search(r"\d", _COUNT.sub(" ", text)):
        return "it holds a number of this patient"
    if r.list == "medications" and not re.sub(r"\b(?:continue|start|same|as before|unchanged)\b|\W", "", r.sig, flags=I):
        return "it has no directions"
    if r.list == "follow_up" and not returns.return_days(r.text, None) and not _PRN.search(r.text):
        return "it names no time for a visit"
    if r.list == "plan":
        if own_words.drugs_said(text):
            return "it names a drug: a drug is kept as a prescription only"
        if returns.return_days(None, text):
            return "a return visit is kept from the follow-up only"
        if m := _HISTORY.search(text) or _TODAY.search(text):
            return f"“{m[0]}” is about this patient today"
        if re.search(r"\bdr\b", text, I) or plan_lines.lines(text, text, text, [], _NOTHING):
            return "somebody has to be told about it: that is kept as an order only"
    return None


def _without_eye(text: str) -> str:
    return " ".join(re.sub(r"\s+([,.;])", r"\1", told._EYE.sub(" ", _BOTH.sub(" ", text or ""))).split()).strip(" ,;")


class Note(BaseModel):
    """The note on the screen."""
    model_config = ConfigDict(extra="forbid")
    medications: list[scribe.MedDraft] = []
    orders: list[scribe.Order] = []
    follow_up: str | None = Field(None, max_length=20000)
    plan_text: str | None = Field(None, max_length=20000)
    assessment_text: str | None = Field(None, max_length=20000)


def _parts(s: str) -> list[str]:
    """"Artificial tears four times a day both eyes, warm compresses twice a day." -> the parts between its commas. A sentence that holds a condition is never cut."""
    if re.search(r"\b(?:if|unless|otherwise|except|instead|but|until|then|when)\b", s, I) or _TODAY.search(s):
        return [s]
    parts = [x.strip(" .") for x in re.split(r",\s+", s)]
    return parts if len(parts) > 1 and all(len(x.split()) > 1 and not re.match(r"(?:and|or|no|not|to|with|for)\b", x, I) for x in parts) else [s]


_SMALL = frozenset("taper continue start begin add keep using use taking prescribe order get obtain return follow recheck see back come in for a an the of and to with at both eyes eye right left ou od os her him up visit check on labs please again".split())


def keep(note: Note, e) -> dict:
    """The rows of this note that make a plan, each in the words that would be kept, and what stays out."""
    rows, left = [], []

    def add(what: str, make, why=None):
        try:
            r = None if why else make()
        except ValueError:
            why = "it cannot be kept as one line"
        if why := why or why_not(r, e):
            left.append({"label": what, "why": why})
        elif r not in rows:
            rows.append(r)

    for m in note.medications:
        add(label({"list": "medications", **m.model_dump()}), lambda m=m: Row(list="medications", name=_without_eye(m.name), sig=_without_eye(m.sig), eyed=m.eye != "NA" or not own_words._oral(f"{m.name} {m.sig}")),
            "a refill belongs to this patient's own list" if m.refill else None)
    for o in note.orders:
        add(label({"list": "orders", **o.model_dump()}), lambda o=o: Row(list="orders", kind=o.kind, title=_SEE.sub(r"\1 the patient", re.sub(r"^\W*(?:please )?(?:order|get|obtain) (?:an? )?(?=\w)", "", _without_eye(o.title), flags=I)), eyed=o.eye != "NA" or bool(told._IMAGING.search(o.title))),
            "treatments are ordered for one patient at a time" if o.kind == "procedure" else None)
    sentences = [s.strip() for s in told.plan_sentences(note.plan_text) if re.search(r"\w", s)]
    back = (note.follow_up or "").strip()
    if not returns.return_days(back, None) and not _PRN.search(back) and returns.return_days(back, note.plan_text):       # the visit that signing would book from the plan
        back = next((s for s in sentences if returns.return_days(None, s) and re.search(returns._RETURN, s, I)), back)
    if back:
        add(label({"list": "follow_up", "text": back}), lambda: Row(list="follow_up", text=_SEE.sub(r"\1 the patient", _BOTH.sub("", back)).strip()))
    # a sentence that says what a line above says already needs no line of its own
    held = {w for x in [*(r.model_dump_json() for r in rows), *(x["label"] for x in left), note.follow_up or ""] for w in sr.words(x)} | _SMALL
    for s in sentences:
        parts = _parts(s)
        for t in parts if why_not(_sentence(s), e) else [s]:
            if not set(sr.words(t)) <= held:
                add(t, lambda t=t: _sentence(t))
    if len(rows) > MOST:
        left += [{"label": label(r.line(None)), "why": f"a plan holds {MOST} lines"} for r in rows[MOST:]]
        rows = rows[:MOST]
    return {"rows": [{**r.kept(), "label": label(r.line(None)), "tick": r.list != "plan" or bool(_ADVICE.search(r.text) or plan_lines.PATIENT.match(r.text))} for r in rows], "left": left}


def _sentence(s: str) -> Row:
    t = _BOTH.sub("", s).strip()[:LONG]
    return Row(list="plan", text=t[:1].upper() + t[1:] + ("" if t[-1:] in ".!?" else "."))


# ---------- beside another patient ----------
_FILLER = frozenset("visual visit next use take continue start keep twice once daily day days times time every hour hours minutes week weeks month months apply avoid advised discussed recommend recommended patient eye eyes needed morning night bedtime per each with for and or as the".split())


# words that are about the medicines, or the tests, as a whole, and what makes such a sentence count: "She wants no drops."
_ANY = {"medications": re.compile(r"\b(?:drops?|drugs?|medic\w+|meds|steroids?|antibiotics?|ointments?|treat\w*|therapy|prescri\w+|bottles?|anything|beta[- ]?blockers?|prostaglandins?|nsaids?|anti[- ]?inflammator\w+|antivirals?)\b", I),
        "orders": re.compile(r"\b(?:test(?:s|ing)?|imaging|scans?|pictures?|photos?|labs?|blood ?work|work[- ]?up|referrals?|orders?|anything)\b", I)}
_AGAINST = re.compile(r"\b(?:no|not|never|none|nothing|without|\w+n't|cannot|stop\w*|hold\w*|skip\w*|avoid\w*|declin\w*|refus\w*|prefer\w*|instead|only|unless|if|until|wait\w*|observ\w*|off|allerg\w*|intoleran\w*|react\w*|burn\w*|sting\w*|respon\w*|side effects?|"
                      r"already|enough|too many|afford|cost\w*|expensive|elsewhere|other|another|different|same|change\w*|switch\w*|start\w*|continu\w*|refill\w*)\b", I)
_FINE = re.compile(r"\W*(?:no missed (?:drops|doses)|medications? (?:list )?reviewed|(?:new )?glasses prescription given|stable on treatment)\W*", I)


def _said(row: dict, sentences: list[str]) -> str | None:
    """The sentence of today that speaks about the same thing."""
    what = row["list"]
    if what == "follow_up":
        hit = lambda s: returns.named_visits(s) or re.search(returns._RETURN, s, I)      # noqa: E731
    elif what == "plan":
        mine = set(sr.content(row["text"])) - _FILLER
        hit = lambda s: mine and len(mine & set(sr.content(s))) >= min(2, len(mine))      # noqa: E731
    elif what == "medications":
        hit = lambda s: any(told._related(s[a:b], row["name"]) for a, b, _ in own_words.drugs_said(s)) or set(re.findall(r"[a-z]{5,}", row["name"].lower())) - _FILLER & set(re.findall(r"[a-z]{5,}", s.lower()))      # noqa: E731
    else:
        about = told._about(row["title"]) - _FILLER
        hit = lambda s: told._things(s) & told._things(row["title"]) or about & told._about(s)      # noqa: E731
    wide = _ANY.get(what)
    return next((s for s in sentences if not _FINE.fullmatch(s) and (hit(s) or wide and wide.search(s) and _AGAINST.search(s))), None)


def _like(line: dict, note: Note) -> str:
    if line["list"] == "medications":
        return "; ".join(label({"list": "medications", **m.model_dump()}) for m in note.medications if told._related(m.name, line["name"]))
    if line["list"] == "orders":
        return "; ".join(o.title for o in note.orders if told._alike(o, line)) or "an order or a visit"
    return (note.follow_up or "").strip(" .") or "a visit"


def beside(rows: list[Row], name: str, eye: str | None, note: Note, masked: str, lists: dict, plan_words: str, dob, day, drafted=()) -> dict:
    """The card: which rows one press files, which are shown unticked because something was said today, and which are not offered, each with its reason."""
    out, off = [], []
    sentences = [" ".join(masked[a:b].split()) for a, b in sr.sentences(masked)]
    words = told.said(masked, drafted)
    before = {a["id"] for a in drug_check.visit(lists, words, note.medications, [], None, [], plan_words, dob, day)}
    for r in rows:
        line = r.line(eye)
        says = label(line)
        where = told.place([line], medications=note.medications, orders=note.orders, follow_up=note.follow_up, plan=note.plan_text)[0]
        why = "In this note already." if where == "there" else f"This note has something like it already: {_like(line, note)}." if where == "unsure" else None
        tips = []
        if r.list == "medications" and not why:
            if has := [m for m in lists["medications"] if told._related(m["name"], r.name)]:
                why = "On the medication list already: " + "; ".join(f"{m['name']}{told._EYES.get(m['eye'] or 'NA', '')} {m['sig'] or ''}".strip() for m in has) + "."
            else:
                fresh = [a for a in drug_check.visit(lists, words, [*note.medications, scribe.MedDraft(name=r.name, eye=line["eye"], sig=r.sig)], [], None, [], plan_words, dob, day) if a["id"] not in before]
                why = " ".join(a["message"] for a in fresh if a["severity"] == "stop") or None
                tips = [a["message"] for a in fresh if a["severity"] != "stop"]
        if why:
            off.append({"label": says, "why": why})
            continue
        quote = _said(line, sentences)
        out.append({"row": line, "label": says, "told": token(name, line), "tick": not quote, "said": quote, "tips": tips})
    return {"name": name, "eyed": any(r.eyed for r in rows), "eye": eye, "rows": out, "out": off}


# ---------- routes ----------
def _mine(conn, plan_id=None) -> list[dict]:
    rows = conn.execute("SELECT plan_id, name, rows, created_at FROM own_plans WHERE gone_at IS NULL AND (%(p)s::uuid IS NULL OR plan_id = %(p)s::uuid) ORDER BY lower(name)", {"p": plan_id}).fetchall()
    if plan_id and not rows:
        raise HTTPException(404, "this plan is not saved any more")
    return rows


@app.get("/own-plans")
def own_plans(user=Depends(auth.require_role("provider")), conn=conn_for):
    return [{"plan_id": p["plan_id"], "name": p["name"], "eyed": any(r.get("eyed") for r in p["rows"]), "rows": [label(Row(**r).line(None)) for r in p["rows"]]} for p in _mine(conn)]


@app.post("/encounters/{encounter_id}/keep-plan")
def keep_plan(encounter_id: UUID, body: Note, user=Depends(auth.require_role("provider")), conn=conn_for):
    """What would be kept of the note on the screen. Stores nothing."""
    e = _own_open_encounter(conn, encounter_id, user, lock=False)
    audit.read(conn, "patients", [e], "patient_id")      # the names, to keep them out
    return keep(body, e)


class Save(BaseModel):
    model_config = ConfigDict(extra="forbid")
    encounter_id: UUID                         # whose names must not be in it
    name: str = Field(max_length=100)
    rows: list[Row] = Field(min_length=1, max_length=MOST)
    replaces: UUID | None = None               # the plan of the same name that was shown


def _name(name: str, e=None) -> str:
    t = cleaned(name)
    if not 2 <= len(t) <= 60 or not _NAMED.fullmatch(t):
        raise HTTPException(422, "Give the plan a name of its own, for example “dry eye”.")
    if e and (why := about_patient(t, e)):
        raise HTTPException(422, f"Choose another name for the plan: {why}.")
    return t


def _taken(conn, name: str, but=None):
    if old := conn.execute("SELECT plan_id, name FROM own_plans WHERE gone_at IS NULL AND lower(name) = lower(%s) AND plan_id IS DISTINCT FROM %s", (name, but)).fetchone():
        raise HTTPException(409, {"code": "name_taken", "message": f"You have a plan called “{old['name']}” already.", "plan_id": str(old["plan_id"])})


@app.post("/own-plans", status_code=201)
def save_plan(body: Save, user=Depends(auth.require_role("provider")), conn=conn_for):
    e = _own_open_encounter(conn, body.encounter_id, user, lock=False)
    audit.read(conn, "patients", [e], "patient_id")
    name = _name(body.name, e)
    for r in body.rows:
        if why := why_not(r, e):
            raise HTTPException(422, f"Not saved: “{label(r.line(None))}”: {why}.")
    if sum(r.list == "follow_up" for r in body.rows) > 1:
        raise HTTPException(422, "a plan has one return visit")
    if body.replaces:
        _mine(conn, body.replaces)
        conn.execute("UPDATE own_plans SET gone_at = now() WHERE plan_id = %s", (body.replaces,))
    _taken(conn, name)
    try:
        return conn.execute("INSERT INTO own_plans (name, rows) VALUES (%s, %s) RETURNING plan_id, name", (name, Jsonb([r.kept() for r in body.rows]))).fetchone()
    except psycopg.errors.UniqueViolation:      # saved in another window at the same moment
        raise HTTPException(409, "You have saved a plan with this name in another window.")


class Name(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=100)


@app.post("/own-plans/{plan_id}/rename")
def rename_plan(plan_id: UUID, body: Name, user=Depends(auth.require_role("provider")), conn=conn_for):
    _mine(conn, plan_id)
    name = _name(body.name)
    _taken(conn, name, plan_id)
    return conn.execute("UPDATE own_plans SET name = %s WHERE plan_id = %s RETURNING plan_id, name", (name, plan_id)).fetchone()


@app.post("/own-plans/{plan_id}/remove")
def remove_plan(plan_id: UUID, user=Depends(auth.require_role("provider")), conn=conn_for):
    _mine(conn, plan_id)
    conn.execute("UPDATE own_plans SET gone_at = now() WHERE plan_id = %s", (plan_id,))
    return {"ok": True}


class Use(Note):
    plan_id: UUID
    eye: Literal["OD", "OS", "OU"] | None = None
    transcript: str | None = Field(None, max_length=100000)      # what was dictated and is in no note yet


@app.post("/encounters/{encounter_id}/use-plan")
def use_plan(encounter_id: UUID, body: Use, user=Depends(auth.require_role("provider")), conn=conn_for):
    """The rows of a plan beside this patient. Stores nothing: the page files the ticked ones into the note, with their tokens."""
    e = _own_open_encounter(conn, encounter_id, user, lock=False)
    p = _mine(conn, body.plan_id)[0]
    draft = _latest_draft(conn, e)
    masked = "\n".join(x for x in (draft["transcript"], deid.mask(body.transcript or "", e["first_name"], e["last_name"], e["dob"])) if x)
    return beside([Row(**r) for r in p["rows"]], p["name"], body.eye, body, masked, chart_lists(conn, e["patient_id"], active_only=True), f"{body.assessment_text or ''}\n{body.plan_text or ''}", e["dob"], e["date_of_service"], draft["content"].get("told"))
