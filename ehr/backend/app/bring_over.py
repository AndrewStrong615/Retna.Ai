"""A clinic brings its patients along from its old system (migration 056): persons with insurance, bookings to come, allergies, medicines and problems, out of CSV files.

The administrator chooses the files; look() says how it understood every column, row by row what it cannot read, who has a chart here already, and what would be brought in.
Nothing is stored before "Bring in" is pressed, and then exactly what was shown (`state`): the server reads the files again and refuses if anything has changed meanwhile.
Rules: nothing is left out in silence (every row that stays behind comes back in a file with its reason); an empty cell means "not asked", never "none"; whoever may be
here already is asked about (patients.alike); the same file twice changes nothing (brought_rows); an import is taken back with one press while nobody has worked on it."""
import base64
import collections
import contextlib
import datetime as dt
import functools
import hashlib
import json
import re
import uuid
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from fastapi import Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, bring_files as bf, call_words, coding, db, hours, insured, med_list, patients
from .bring_files import Unread, Waits, said
from .calls import _NEWEST, _WAITS
from .main import NONE, NONE_OF, _reminders_met, app, conn_for
from .patients import plain
from .scribe_review import sides
from .textcheck import required_text, trim

SOURCE = "old system"                      # stands beside every entry, on the chart and in the drug check's warning
MAX_BYTES = 30_000_000
SHIFTED = ". Put every cell into its column, then empty this one"
SHOWN = 200                                # rows named on the page; the file of leftovers has all of them


class FileIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=300, pattern=r"^[^\x00-\x1f]*$")
    data: str = Field(max_length=MAX_BYTES * 4 // 3 + 4)                        # base64
    kind: Literal["patients", "appointments", "allergies", "medications", "problems"] | None = None      # said by the administrator; None: read off the headings
    columns: dict[int, str] = {}                                               # the same for single columns: {number of the column: field, or "" for "not needed"}
    dates: Literal["mdy", "dmy"] | None = None
    names: Literal["first_last", "last_first"] | None = None
    heads: Literal["yes", "no"] | None = None                                  # is the first row a heading? None: seen by what stands in it


class LookIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    files: list[FileIn] = Field(min_length=1, max_length=20)
    payers: dict[str, Annotated[str, Field(max_length=80, pattern=r"^[^\x00-\x1f]*$")]] = {}      # the insurer as the file calls it: its payer ID; "" = these patients come without it
    doctors: dict[str, UUID | None] = {}           # the doctor as the file calls them: who that is here
    answers: dict[str, str] = Field({}, max_length=bf.MAX_ROWS)      # "file:row": this chart is the same person ("row:0:12": the person of that row), or "new"
    words: dict[str, Literal["on", "over"]] = {}      # "medications:on hold": what a word of the old system's status means


class BringIn(LookIn):
    state: str                                     # what the administrator saw


ICD10 = functools.cache(coding.icd10)              # asked for every diagnosis of a file


# ---------- what one cell means ----------

_VAGUE = {"yes", "y", "no", "n", "true", "false", "see chart", "see notes", "see list", "see note", "multiple", "various", "unable to obtain", "not on file", "not recorded", "pending", "see attached", "other", "n/r"}
_ELSEWHERE = re.compile(r"(?:please )?(?:see|refer to)\b.*\b(?:list|chart|notes?|attached|attachment|scan\w*|paper|records?|document\w*|below|above)|(?:\w+ )?(?:list )?(?:reviewed|reconciled|updated)", re.I)

# What the old system's words for a row mean. Only what cannot be mistaken; every other word is ONE question on the page for all its rows (Asked.word): "Left message" is a booking that stands, and
# "CXL" one that does not, and no list of such words is ever complete.
_STILL = r"active(?: (?:medications?|meds?|problems?|allerg(?:y|ies)|diagnosis|rx|prescription|list|confirmed|verified|chronic|ongoing|current|taking|prn|as needed))*"      # "Active - Discontinued", "active until 2020", "active?" are asked about
_WORDS = {   # topic: (stands, over). Whole words of the cell, or its beginning where the pattern says so.
    "appointments": (r"scheduled|confirmed|booked|active|open|new|pending|unconfirmed|not confirmed|tentative|reserved|sched|conf",
                     r"cancel(?:l?ed|lation)?\b.*|cxl|cancld|canc|no ?show\b.*|missed|completed?|checked (?:in|out)|arrived|seen|done|deleted?|void(?:ed)?|bumped|dnka"),
    "medications": (_STILL + r"|current|currently taking|taking|still taking|yes|y|true|1|ongoing|chronic|continue[ds]?|in use",
                    r"inactive\b.*|stopped\b.*|discontinued\b.*|d/?c'?d?|no|n|false|0|not taking\b.*|no longer taking\b.*|not active|entered in error|in error|deleted|void(?:ed)?|historical|past"),
    "allergies": (_STILL + r"|current|confirmed|verified|yes|y|true|1",
                  r"inactive\b.*|resolved\b.*|refuted\b.*|no|n|false|0|not active|not allergic|entered in error|in error|deleted|void(?:ed)?|ruled[ -]out|historical|past"),
    "problems": (_STILL + r"|current|confirmed|verified|yes|y|true|1|ongoing|chronic|existing",
                 r"inactive\b.*|resolved\b.*|refuted\b.*|no|n|false|0|not active|entered in error|in error|deleted|void(?:ed)?|ruled[ -]out|rule[ -]out|r/o|family history|fh|denie[sd]|historical|past"),
    "patients": (r"active|current|new|established|existing|yes|y|true|1|alive|living", r"deceased\b.*|died\b.*|dead|expired|test|test patient|deleted|duplicate|merged\b.*"),
}
_WORDS = {k: tuple(re.compile(x, re.I) for x in v) for k, v in _WORDS.items()}
_YES, _NO = {"yes", "y", "t", "true", "1", "x"}, {"no", "n", "f", "false", "0", ""}
UNTICKED = "nothing, where others are marked"
# An entry whose own words say that it is over, or was never true. It stays behind with the question: neither "still true" nor "over" may be a guess.
_NOT_NOW = {
    "allergies": r"resolved|no longer|inactive|refuted|not allergic|tolerate[sd]?|outgr[eo]w\w*|entered in error|family history|fhx?|(?:grand)?mother|(?:grand)?father|ruled out",
    # a medicine is judged as "name | directions": "D/C" in the name or at the beginning of the directions is over, at the end of a taper it is what the patient shall do
    "medications": r"stopped|stop taking(?! if| when| after)|stop (?:on )?\d+/\d+|(?<!until )(?<!when )(?<!if )(?<!then )discontinued|d/?c'?e?d|d/?c(?=[^|]*\|)|(?<=\| )d/?c(?!\W*(?:after|when|if|in|once)\b)|held|(?:completed|hold)(?=\W*\|)|(?<=\| )(?:completed|hold)(?=\W*$)|not taking|not currently taking|no longer|inactive|on hold|never took|never started|entered in error",
    "problems": r"resolved|inactive|ruled out|rule out|r/o|no longer|entered in error|refuted|(?:grand)?mother|(?:grand)?father|sister|brother|aunt|uncle|cousin|mom|mum|dad|son|daughter|siblings?",
}
_NOT_NOW = {k: re.compile(rf"(?<![\w/])(?:{v})(?!\w)", re.I) for k, v in _NOT_NOW.items()}
_CALLED_OFF = re.compile(r"\b(?:cancel(?:l?ed|led|s|l?ing|l?ation)?|cancld|cxl(?:'?d)?|cx'?d|no.?show(?:ed|s)?(?! (?:fee|letter|policy))|(?:rescheduled|resched|r/s)(?!(?: pt| patient)? from\b))\b", re.I)
_LINKING = re.compile(r"\b(?:corneal )?(?:collagen )?cross.?link\w*|\bcxl(?=\W*(?:o\.?[dsu]\b\.?|epi.?o|/ ?prk|for (?:keratoconus|kcn)))", re.I)      # CXL: corneal cross-linking, or cancelled
AFTERNOON = "times like 2:30 without AM or PM"
_NO_INSURER = {"selfpay", "self", "cash", "uninsured", "privatepay", "noinsurance", "none", "selfpayer", "patientpay", "cashpay", "notinsured", "noins"}
_RELATION = {"self": "self", "patient": "self", "insured": "self", "same": "self", "18": "self", "s": "self", "subscriber": "self", "policyholder": "self", "own": "self",
             "spouse": "spouse", "husband": "spouse", "wife": "spouse", "01": "spouse", "partner": "spouse", "domesticpartner": "spouse",
             "child": "child", "son": "child", "daughter": "child", "19": "child", "dependent": "child", "parent": "child", "father": "child", "mother": "child", "stepchild": "child", "other": "other", "guardian": "other", "grandchild": "other", "g8": "other"}


_NONE_TOO = NONE_OF | {"has", "have", "is", "are", "of", "the", "on", "at", "not", "file", "active", "problem", "problems", "diagnosis", "diagnoses", "taking", "situation", "verified", "confirmed", "reviewed", "allergic", "listed", "recorded", "time",
                         "this", "documented", "entered", "conditions", "condition", "ever", "patients", "pts", "takes", "take", "exam", "examination", "status", "assess", "obtain", "contributory", "findings"}
_NONE_HERE = NONE | {"negative", "nothing", "zero", "0", "nkad", "ndka", "noncontributory", "non", "unknown", "unable", "healthy", "normal", "wnl", "unremarkable"}
_DENIED = re.compile(r"^(?:patient |pt )?(?:has |is |reports )?(?:no|not|denie[sd]|without|negative for|none|nil)\b|\bn\W?k\W?(?:d\W?)?a\b|\bno known\b|\bnot allergic\b|[-:,(]\s*(?:none|no|negative|denie[sd])\W*$", re.I)


def no_entry(text: str) -> bool:
    """"NKDA", "none", "No known drug allergy (situation)": says that there are none. Never stored as an entry, and not as an answer either: a technician asks at the first visit.
    "No latex allergy" or "NKDA except sulfa" name something: nobody can say from here whether it is there, so the row stays behind."""
    words = set(re.sub(r"[^\w']|_|(?<=\d)(?=\D)", " ", re.sub(r"[./]", "", text.lower())).split())
    if words <= _NONE_HERE | _NONE_TOO and (not words or bool(words & (_NONE_HERE | {"not"}))):
        return True
    if not re.search(r"[^\W\d_]", text):
        raise Unread(f'"{text[:80]}" has no words: what is it?')
    if _DENIED.search(re.sub(r"^\W+", "", text)):
        raise Unread(f'"{text[:80]}": does it say that there is none, or that there is one?')
    return False


def no_day(cell: str) -> bool:
    """Empty, "no", or the empty date of old databases: nothing has ended."""
    low = bf.split_time(cell)[0].lower()
    if low == "x":      # a tick
        return False
    if low in _NO or not said(low) or not re.search(r"\w", low) or re.fullmatch(r"0+[-/.]0+[-/.]0+|0?0:00(?::00)?|12:00(?::00)?\s*am", low):
        return True
    if not re.fullmatch(r"\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}", low):
        return False
    year = max(map(int, re.findall(r"\d+", low)))
    return year > 31 and "0001" in low or 100 < year <= 1901 or year >= 2078 or bool(re.fullmatch(r"0?1/0?1/1970|1970-01-01", low))


def over(row, kind, asked) -> str | None:
    """Why this entry is no longer true, by the old system's own words; None = it stands. A word that is not surely understood is asked about: neither "still taken" nor "stopped" may be a guess."""
    for cell in (*row.all("status"), *row.all("active"), *row.unticked()):
        if asked.word(kind, cell) == "over":
            return f'"{cell.lower()[:40]}" in the old system'
    for ended in row.all("ended"):
        low = ended.lower()
        if no_day(ended):
            continue
        if low in _YES or _WORDS[kind][1].fullmatch(low):
            return "ended in the old system"
        if low in ("present", "to date", "never", "indefinite", "indefinitely", "none planned") or _WORDS[kind][0].fullmatch(low):
            continue
        if not re.search(r"\d", low):
            raise Unread(f'end "{ended}": is it over?')
        try:
            if row.file.day("ended", ended, "end") <= row.file.today:
                return "ended in the old system"
        except Unread as x:
            ways = set()
            for order in ("mdy", "dmy"):      # 3/2/2019: whichever way it is read, it is over
                with contextlib.suppress(Unread):
                    ways.add(bf.day(ended, order, False, row.file.today, "end") <= row.file.today)
            if not bf.two_numbers(ended) or len(ways) != 1:
                raise Unread(f'end "{ended}" {x}') from None
            if ways.pop():
                return "ended in the old system"
    return None


def side_of(cell: str, words: str, named=bf.eye_in) -> str:
    """The eye of an entry: its own column, else its words. When both name one, they have to agree."""
    a, b = bf.eye(cell), named(words)
    if a != "NA" and b != "NA" and a != b:
        raise Unread(f'the eye is "{cell}", but the words say "{words[:60]}"')
    return a if a != "NA" else b


_COUNTED = r"(?:tab|cap|pill|drop|gtt|puff|spray|unit|patch|spoon|tsp|tbsp|ribbon)"
_HOW_OFTEN = r"(?:x\b|times?\b|-|to\b|h|d|w|am\b|pm\b)"      # "2 times daily", "2-3 times", "2h", "2 pm": no 2 of how many
_AMOUNT = re.compile(r"%|\d\s*(?:mg|mcg|ug|g|ml|unit|iu|meq)\b", re.I)
_BODY = re.compile(r"[FIJKMNOPRUVWXY]|C(?!69|4[34]\.1)|G(?!4[35])|H[6-9]|L(?!71|82)|Q(?!1[0-5])|S(?!0[0145])|T(?!15|26|85)")      # ICD-10 chapters whose left and right are not eyes
_LIMB = re.compile(r"\b(?:knee|hip|shoulder|rotator|elbow|wrist|hand|finger|thumb|carpal|arm|leg|ankle|foot|toe|heel|rib|breast|lung|kidney|renal|ovar\w+|stroke|cva|hemipar\w+|hemipleg\w+|sciatica|ear|hearing|otitis|tinnitus|femur|tibia|"
                   r"bunion|hernia|carotid|bundle branch|thyroid|testi\w+|amputat\w+)\b", re.I)
_OF_EYES = re.compile(r"eye|orbit|ophthalm|ocul|visi?on|visual|retin|\b(?:iri[st]|uve|macul|lids?\b|optic)|cornea|amauros|proptos|cataract|glaucom", re.I)      # "Thyroid eye disease", "Hand motions vision"
_CODE = re.compile(r"[(\[]?\b([A-Z]\d[\dA-Z](?:\.?[\dA-Z]{1,4})?)\b[)\]]?")
_ICD9 = re.compile(r"V\d{2}(?:\.?\d{1,2})?|\d{3}(?:\.?\d{1,2})?|E\d{3}(?:\.\d)?")      # its V43.1 is a lens implant, in ICD-10 the V codes are road accidents


def _codes(text: str) -> list[str]:
    """Everything among the words that is surely a code."""
    return [m[1] for m in _CODE.finditer(text) if not _ICD9.fullmatch(m[1]) and ("." in m[1] or m[1] in ICD10() or re.fullmatch(r"[A-Z]\d\d[\dA-Z]{2,4}", m[1]))]


def _code_in(text: str) -> tuple[str, str]:
    """(code, the words without it): "J45.909", "H40.1131 Primary open-angle glaucoma", "Dry eye (H04.123)". Without this no drug check would know that J45.909 is asthma. "B12 deficiency" holds none."""
    for m in _CODE.finditer(text):
        raw = m[1].replace(".", "")
        code = f"{raw[:3]}.{raw[3:]}" if len(raw) > 3 else raw
        if (m.start() == 0 or m.end() == len(text.rstrip(" .,;"))) and not _ICD9.fullmatch(m[1]) and (code in ICD10() or m[1] in _codes(text)):
            words = re.sub(r"^[^\w(\[]+|[^\w)\]%]+$", "", f"{text[:m.start()]} {text[m.end():]}")
            return code, trim(re.sub(r"^[(\[]([^()\[\]]*)[)\]]$", r"\1", words))
    return "", text


def entry(kind: str, get, said_none) -> list[tuple[dict | None, str]]:
    """What a row of allergies, medicines or problems says: [(the entry as it is stored, "")] or [(None, why it is left out)]."""
    if kind == "allergies":
        what, reaction, how = said(get("substance")), said(get("reaction")), trim(get("severity")).lower()
        level = how if how in ("mild", "moderate", "severe") else {"high": "severe", "critical": "severe", "life threatening": "severe", "life-threatening": "severe", "low": "mild", "medium": "moderate"}.get(how)
        if said(how) and not level:
            reaction = "; ".join(x for x in (reaction, how) if x)
        if not what and (reaction or level):
            raise Unread("the allergy has no name")
        rows = [(x, reaction, level) for x in (_list(what) if not reaction else [what])]
        out = []
        for x, r, s in rows or [("", "", None)]:
            if no_entry(x):
                if r and not re.fullmatch(r"n\W?k\W?d?\W?a|none.*|no .*", r, re.I):
                    raise Unread(f'"{x}", but the reaction is "{r}"')
                said_none.append(1)
                out.append((None, "no allergy named"))
            elif re.fullmatch(r"n\W?k\W?d?\W?a", r, re.I):
                raise Unread(f'"{x}", but the reaction is "{r}"')
            elif m := _NOT_NOW[kind].search(x):
                raise Unread(f'allergy "{x[:80]}" says "{m[0]}": is it still true?')
            elif x.lower() in _VAGUE or _ELSEWHERE.fullmatch(x):
                raise Unread(f'allergy "{x}" names no substance')
            elif len(x) > 120 or len(r) > 200:
                raise Unread("allergy or reaction is too long (120 and 200 letters)")
            else:
                out.append(({"substance": x, "reaction": r or None, "severity": s}, ""))
        return out
    if kind == "medications":
        name, strength, unit = said(get("drug")), said(get("strength")), said(get("units"))
        route = said(get("route"))
        eye = get("eye") or (route if bf._squash(route) in bf.EYES else "")
        if route and (bf._squash(route) in bf.EYES or bf._squash(route) in bf.NO_ROUTE):
            route = ""
        dose = f"{strength} {unit}".strip() if unit and not re.search(r"[a-z%]", strength, re.I) else strength
        directions = said(get("sig"))
        plainly = lambda s: re.sub(r"(\.\d*?)0+(?=\D|$)", r"\1", re.sub(r"(?<![\d.])0(?=\.\d)", "", s.replace(" ", ""))).replace(".%", "%")      # noqa: E731  (0.50% and .5% are one)
        count = dose.isdecimal()      # a bare 2 is how many, unless the name shows it as a strength: not the 2 of "AREDS 2", nor the 30 of "Novolin 70/30"
        named = bool(dose) and bool(re.search(rf"(?<![\d./]){re.escape(plainly(dose))}(?!\d)" + r"(?=%|mg|mcg|ug|g\b|ml|unit|iu|meq)" * count, plainly(name), re.I))
        if named and count and re.match(_COUNTED, directions, re.I):
            raise Unread(f'"{name}", {dose} and "{directions[:60]}": is {dose} the strength, or how many?')
        if not named and "%" in dose and "%" in name:
            raise Unread(f'"{name}" with the strength "{strength}": which one is right?')
        amount = "" if named or _AMOUNT.search(dose) and not _AMOUNT.search(name) else dose      # "1 drop": how much of it, not how strong it is; "20 mg" beside "Prednisone 5 mg" too
        sig = " ".join(dict.fromkeys(x for x in (amount, directions, said(get("often")), route) if x and (x == directions or not (re.search(rf"^(?:\W*(?:take|instill|use|apply|inject|inhale))?\W*{x}(?![\d.]*\d)(?!\W*{_HOW_OFTEN})|(?<![\d./-]){x}\s*{_COUNTED}", directions, re.I) if x.isdecimal() else bf.within(x, directions)))))
        if not name and (strength or sig):
            raise Unread("the medicine has no name")
        if no_entry(name):
            said_none.append(1)
            return [(None, "no medicine named")]
        if name.lower() in _VAGUE or _ELSEWHERE.fullmatch(name):
            raise Unread(f'medicine "{name}" names no drug')
        if m := _NOT_NOW[kind].search(f"{name} | {sig}"):
            raise Unread(f'"{name[:80]}{", " + sig[:80] if sig else ""}" says "{m[0]}": is it still taken?')
        if dose and not amount and not named:
            name = f"{name} {dose}"
        if len(name) > 120 or len(sig) > 200:
            raise Unread("medicine or directions are too long (120 and 200 letters)")
        return [({"name": name, "eye": side_of(eye, f"{name} {sig} {said(get('route'))}"), "sig": sig or None}, "")]
    text, code, note = said(get("description")), re.sub(r"^\W+|\W+$", "", said(get("code")).upper()), ""
    if len(_codes(code)) > 1:      # "E11.3292, Z79.4": every code is a disease the drug check has to know. The words belong to the first one, or word by word to each
        codes = re.findall(r"[^\s,;/|&+]+", code)
        words = [x for x in (trim(p) for p in re.split(r"[;|\n]", text)) if x]
        if len(codes) != len(_codes(code)) or len(words) not in (0, 1, len(codes)):
            raise Unread(f'"{text[:60]}" with the codes "{code[:60]}": write one diagnosis into each row')
        words += [""] * (len(codes) - len(words))
        return [x for w, k in zip(words, codes) for x in entry(kind, lambda c, w=w, k=k: w if c == "description" else k if c == "code" else get(c) if c == "eye" else "", said_none)]
    code = code.replace(" ", "")
    several = [x for x in (trim(p) for p in re.split(r"[;|\n]", text)) if x]
    if len(set(_codes(text))) > 1 or len(several) > 1 and _codes(text) and not code:      # "H40.1131; J45.909", "Diabetes E11.9, COPD J44.9": each is a diagnosis of its own, or the drug check would only know one of them
        only = not re.search(r"[^\W_]", _CODE.sub("", text)) and len(_CODE.findall(text)) == len(_codes(text))
        parts = _codes(text) if only else several if len(several) > 1 else [x for x in (trim(p) for p in re.split(r",|\s/\s", text)) if x]
        if code or any(len(_codes(p)) > 1 or not _codes(p) and (len(several) < 2 or bf._squash(p) in bf.EYES) for p in parts):
            raise Unread(f'"{text[:80]}" holds more than one code: write one diagnosis into each row')
        return [x for p in parts for x in entry(kind, lambda c, p=p: p if c == "description" else get(c) if c == "eye" else "", said_none)]
    inside, words = _code_in(text)
    if inside and code in ("", inside, inside.replace(".", "")):
        code, text = inside, words
    elif inside:
        raise Unread(f'code "{code}" beside "{text[:80]}": which one is right?')
    old = _ICD9.fullmatch(code)
    if re.fullmatch(r"[A-Z]\d[\dA-Z][A-Z0-9]{1,4}", code):
        code = f"{code[:3]}.{code[3:]}"
    known = ICD10().get(code) if code else None
    if code and (old or not re.fullmatch(r"[A-Z]\d[\dA-Z](\.\w{1,4})?", code)):
        note, code, known = f'code "{said(get("code"))}" is not ICD-10 and is left out', "", None
    text = text or known or ""
    if not text and code:
        raise Unread(f'code "{code}" has no words beside it, and it is not in our list')
    if no_entry(text):
        if note:
            raise Unread(note.replace(" and is left out", ", and there are no words"))
        return [(None, "no diagnosis named")]
    if text.lower() in _VAGUE or _ELSEWHERE.fullmatch(text):
        raise Unread(f'diagnosis "{text}" names no disease')
    if m := _NOT_NOW[kind].search(text):
        raise Unread(f'diagnosis "{text[:80]}" says "{m[0]}": is it still true?')
    cell = get("eye")
    by = coding.eye({"icd10": ICD10()}, {"code": code}) if code else "NA"
    limb = _BODY.match(code) or by == "NA" and not re.match(r"H[0-5]", code) and _LIMB.search(text) and not _OF_EYES.search(text)
    if limb and bf._squash(cell) in bf.EYES:      # breast cancer, right; knee pain, left
        text, cell = text if bf.within(cell, text) else f"{text}, {cell}", ""
    if len(text) > 200:
        raise Unread("diagnosis is longer than 200 letters")
    side = "NA" if limb else side_of(cell, text, bf.eye_of_disease)
    hint = "NA" if limb else bf.hint_of_eye(text)
    if "NA" not in (hint, side) and hint != side:
        raise Unread(f'the eye is {side}, but the words say "{text[:60]}"')
    if not limb and by not in ("NA", side):
        if side != "NA" or hint not in ("NA", by):
            raise Unread(f'code "{code}" is for {by}, but the row says {side if side != "NA" else hint}')
        side = by
    return [({"code": code or None, "description": text, "eye": side}, note)]


def _list(cell: str) -> list[str]:
    """Several entries in one cell. Only signs that cannot be part of a name cut: "Penicillin, hives" stays as it is."""
    return [x for x in (trim(p) for p in re.split(r"[;|\n•]|(?<=\)),", cell)) if x]


# ---------- the files ----------

class Row:
    __slots__ = ("file", "n", "cells", "read", "out", "why", "notes", "person", "made")

    def __init__(self, file, n, cells, read=False):
        self.file, self.n, self.cells, self.read = file, n, cells, read      # read: its cells stand in their columns
        self.out, self.why, self.notes, self.person, self.made = "", "", [], None, []      # out: new | here | skip | bad | ask

    def left(self, out, why):
        self.out, self.why = out, why

    def all(self, field) -> list[str]:
        """What the columns of a field say, one after the other, empty ones left out."""
        return [self.cells[i] for i in self.file.at[field] if self.cells[i]] if self.read else []

    def get(self, field) -> str:
        v = self.all(field)
        return v[0] if len(v) == 1 else next((x for x in v if said(x)), "")

    def unticked(self) -> list[str]:
        """A column "Active" with an X in some rows and nothing in this one: nothing says whether it stands, so it is asked about, once for all of them."""
        return [UNTICKED] * (self.read and any(not self.cells[i] for i in self.file.ticked))

    def numbers(self) -> list[tuple[int, str]]:
        """(column, number) for every number the old system gives this patient."""
        return [(i, said(self.cells[i])) for i in self.file.at["number"] if said(self.cells[i])] if self.read else []


class File:
    def __init__(self, i: int, f: FileIn, today: dt.date):
        self.i, self.name, self.asked, self.today = i, f.name, f, today
        self.kind, self.heads, self.fields, self.rows, self.says, self.stop, self.order, self.mixed, self.either = f.kind, [], [], [], [], None, None, False, None
        self.both, self.ways, self.headless, self.guess = False, {}, False, False
        self.clash = None
        self.taken = ""      # its number and the patients' have different names, and are taken for the same one
        self.cells, self.ticked, self.kin, self.relations = [], [], [], []
        self.sha, self.said_none, self.head_row, self.phones, self.blind = "", [], 0, 0, 0      # blind: rows for a chart that was here already, found by nothing but its number; phones: patients whose second number has no place here
        try:
            self._read(f, today)
        except Unread as x:
            self.stop = str(x)

    def _read(self, f, today):
        try:
            data = base64.b64decode(f.data, validate=True)
        except ValueError:      # also letters that are none of base64
            raise Unread("The file did not arrive whole. Choose it again.") from None
        self.sha = hashlib.sha256(data).hexdigest()
        text, guessed = bf.text_of(data)
        if not text.strip():
            raise Unread("The file is empty.")
        found = list(bf.records(text, bf.delimiter_of(text.split("\n"))))
        if len(found) > bf.MAX_ROWS:
            raise Unread(f"The file has more than {bf.MAX_ROWS:,} rows. Export it in parts.")
        first = [(k, r) for k, r in enumerate(found[:15]) if r[1] and len(r[1]) > 1]
        if not first:
            raise Unread("There are no columns in this file. The old system has to write a CSV file: a heading, then one row per entry.")
        k = next((k for k, r in first if bf.kind_of(r[1])), None)
        self.guess = k is None                       # no row with headings we know: the first one is a heading, or a patient already. Seen by its cells, and the page asks.
        if k is None:
            k = first[0][0]
            self.headless = f.heads == "no" or f.heads is None and any(re.search(r"\d{3}|\d[/.-]\d", c) for c in found[k][1])
        elif not f.kind:
            self.kind = bf.kind_of(found[k][1])
        above = [r for r in found[:k]]
        if above:
            self.says.append(f"The heading is in row {found[k][0]}. Not brought in, above it: " + "; ".join(trim(" ".join(r[2].split()))[:80] for r in above[:3]) + ("; ..." if len(above) > 3 else ""))
        self.head_row, body = found[k][0], found[k + 1:]
        if self.headless:
            self.heads, body = [f"column {i + 1}" for i in range(len(found[k][1]))], found[k:]
        else:
            self.heads = [h or f"column {i + 1}" for i, h in enumerate(found[k][1])]
        most = bf.width_of([r for _, r, _ in body])      # some systems end every row with a comma, but not the heading; cells no column stands above have to be empty in every row
        wide = [len(r) for _, r, _ in body if r]
        if most > len(self.heads) and wide.count(most) >= len(wide) * 0.9 and not any(any(r[len(self.heads):]) for _, r, _ in body if r and len(r) == most):
            self.heads += [f"column {i + 1}" for i in range(len(self.heads), most)]
        self.cells = body
        if not self.kind:
            raise Unread("It is not clear what stands in this file. Say it above, then what each column is.")
        told = bf.told(self.heads)
        self.names = f.names or told.get("names")
        auto, mine = bf.columns(self.kind, self.heads), {i: c for i, c in f.columns.items() if i < len(self.heads) and (c == "" or c in bf.FIELDS[self.kind])}
        self.fields = [mine.get(i, "" if c in mine.values() and c not in bf.SEVERAL else c) for i, c in enumerate(auto)]
        self.theirs = {i: h for i, h in bf.not_theirs(self.kind, self.heads).items() if i not in mine and not self.fields[i] and bf.columns(self.kind, [self.heads[i]])[0] not in self.fields}
        self.at = collections.defaultdict(list)
        for i, c in enumerate(self.fields):
            if c and not bf.ours(self.heads[i]):
                self.at[c].append(i)
        self._need()
        width = len(self.heads)
        free = [i for i, h in enumerate(self.heads) if not self.fields[i] and i not in mine and not bf.ours(h)]
        self.kin = [i for i in free if self.kind not in ("patients", "appointments") and bf.KIN.match(bf._squash(self.heads[i]))]      # "Condition, Relationship, ICD10": the mother's glaucoma
        self.relations = [i for i in free if self.kind == "patients" and re.match(r"(?:patient|pt)?rel(?:ation|to|code|$)", bf._squash(self.heads[i])) and not bf._PERSON.search(bf._squash(self.theirs.get(i, ""))) and not re.search(r"emergency|contact|nextofkin|employer|guarantor", bf._squash(self.heads[i]))]
        for i in (*self.at["active"], *self.at["status"]):
            marks = [r[i].lower() for _, r, _ in body if r and i < len(r) and r[i]]
            if marks and set(marks) <= _YES:
                self.ticked.append(i)
        why = next((i for i, h in enumerate(self.heads) if h.startswith(bf.OURS[1])), None)
        self._dates(f.dates or told.get("dates"), body)
        for n, r, whole in body:
            row = Row(self, n, r or [whole])
            self.rows.append(row)
            if r is None:
                row.left("bad", "a quotation mark is opened and not closed")
            elif len(r) != width:
                row.left("bad", f"has {len(r)} cells, the heading has {width - 2 * (why is not None)}" + (": a comma inside a name or an address?" if len(r) > width else "") + SHIFTED)
            elif why is not None and SHIFTED.strip() in r[why]:      # it came back as it went out: every cell may stand in the wrong column
                row.left("bad", trim(r[why].split(" [")[0]))
            elif bf.broken([r[i] for i in range(width) if self.fields[i]], guessed):
                row.left("bad", "has letters that cannot be read: export the file as UTF-8")
            else:
                row.read = True
        if guessed and (odd := sorted({w for r in self.rows if r.read for c in ("last", "first", "name", "holder_last", "holder_first", "holder_name") for v in r.all(c) if not v.isascii() for w in v.split() if not w.isascii()})):
            self.says.append(f"The file does not say its alphabet. Are these names right: {', '.join(odd[:20])}{' ...' if len(odd) > 20 else ''}? If not, export it as UTF-8.")
        last = self.cells[-1] if self.cells else None
        if last and not text.endswith("\n") and (last[1] is None or len(last[1]) < width):
            self.says.append(f"The file breaks off in row {last[0]}. What stood behind it is missing: export it again.")
        elif last and not text.endswith("\n"):
            self.says.append(f"The file ends without a line break. Is its last row whole? \"{trim(last[2])[-60:]}\"")
        if not self.rows:
            raise Unread("There is only a heading in this file, no rows.")

    def head(self, i) -> str:
        """Which number a column holds: "mrn", or with its whole heading when the file has two that sound alike ("ID" and "Patient ID")."""
        h = bf.head_of(self.heads[i])
        return h if sum(bf.head_of(self.heads[j]) == h for j in self.at["number"]) < 2 else f"{h}/{bf._squash(self.heads[i])}"

    @functools.cached_property
    def by_24(self) -> bool:
        """Times are written 14:30 in this file, so 2:30 is not the afternoon."""
        def hour(cell, bare):
            cell = bf.begins(cell)
            with contextlib.suppress(Unread):
                parts = bf.split_time(cell)[1] or bare and bf.clock(cell)
                return int(parts[0]) if parts else 0
            return 0
        return any(hour(r.get("time"), True) >= 13 or hour(r.get("day"), False) >= 13 for r in self.rows)

    def _dates(self, chosen, body):
        """How every date column is written, each for itself: a birthday of 14.03.1950 does not say how 1/5/2027 is meant. A column that does not show it goes by the others only if they are written alike."""
        cols = {c: [i for i in self.at[c]] for c in ("dob", "day", "ended", "holder_dob", "holder_dob2", "died") if self.at[c]}
        cells = {c: [bf.begins(r[i]) for _, r, _ in body if r for i in at if i < len(r) and r[i]] for c, at in cols.items()}      # a range of times behind the day must not hide the day
        found = {c: (bf.order_of(v), bf.style_of(v)) for c, v in cells.items()}
        shows = {c: any(max(p) > 12 >= min(p) for v in cells[c] if (p := bf.two_numbers(v))) for c in cells}
        for c, ((order, mixed, either), style) in found.items():
            if not shows[c] and either:
                like = {o for d, ((o, m, _), s) in found.items() if shows[d] and s == style and not m}
                order = like.pop() if len(like) == 1 else None
            if chosen and (mixed or not order or not shows[c]):
                order, mixed = chosen, False
            self.ways[c] = (order, mixed)
            if c != "ended" and bf.by_excel(cells[c]):
                self.ways[c] = ("excel", False)
        open_ = [c for c, (o, m) in self.ways.items() if (o is None or m) and found[c][0][2]]
        self.both = any(f[0][1] for f in found.values())                       # said on the page, also when somebody has decided it
        ask = next((c for c in open_), None) or next((c for c in found if found[c][0][2]), None)
        orders = {c: o for c, (o, _) in self.ways.items() if found[c][0][2] and o in ("mdy", "dmy")}
        self.order, self.mixed = (None, bool(ask and found[ask][0][1])) if open_ or len(set(orders.values())) != 1 else (next(iter(orders.values())), False)
        if len(set(orders.values())) > 1:
            self.says.append("The dates are not all written alike: " + ", ".join(f"{bf.FIELDS[self.kind][c][0].lower()} {'day' if o == 'dmy' else 'month'} first" for c, o in orders.items()) + ".")
        self.either = found[ask][0][2] if ask else None

    def day(self, field, text, what="birth"):
        order, mixed = self.ways.get(field, (None, False))
        if order == "excel":
            if bf._YMD.fullmatch(bf.split_time(text)[0]) or max(bf.two_numbers(text) or (0,)) <= 12:
                raise Unread("was changed by Excel (day and month swapped): export the file again and do not open it before")
            order = None
        return bf.day(text, order, mixed, self.today, what)

    def _need(self):
        has = lambda *c: any(self.at[x] for x in c)      # noqa: E731
        named = has("name") or has("last") and has("first")
        miss = []
        if self.kind == "patients":
            miss = ["the last name and the first name"] * (not named) + ["the birthday"] * (not has("dob"))
        else:
            if not has("number") and not (named and has("dob")):
                miss = ["the patient's number (or name and birthday)"]
            miss += {"appointments": ["the day"] * (not has("day")), "allergies": ["what the patient is allergic to"] * (not has("substance")),
                     "medications": ["the medicine"] * (not has("drug")), "problems": ["the diagnosis"] * (not has("description", "code"))}[self.kind]
        if miss:
            raise Unread(f"No column is known for {' and '.join(miss)}. Say below which one it is.")

    def birthday(self, text, today, what="birthday", field="dob"):
        try:
            d = self.day(field, text)
        except Unread as x:
            raise Unread(f'{what} "{text}" {x}') from None
        if not dt.date(1900, 1, 1) < d <= today:
            raise Unread(f'{what} "{text}" is {"in the future" if d > today else "no real birthday"}')
        return d

    def view(self, today) -> dict:
        """How the file was understood, for the page."""
        count = collections.Counter(r.out for r in self.rows)
        why = collections.Counter(r.why for r in self.rows if r.out in ("skip", "here"))
        behind = [(r.n, "; ".join(x for x in (r.why if r.out != "here" else "", *r.notes) if x), r.cells) for r in self.rows if r.out in ("bad", "ask", "skip") or r.notes]
        filled = [sum(1 for _, r, _ in getattr(self, "cells", []) if r and i < len(r) and r[i]) for i in range(len(self.heads))]
        some = next((f"{a}/{b}" for a, b in [self.either] if self.either), None) if self.either else None
        return {"name": self.name, "kind": self.kind, "stop": self.stop, "says": [*self.says, *([f"Taken for the same number: {self.taken}."] if self.taken else []), *([f"{self.phones} patients have a second phone number. A chart has room for one, and the first is taken."] if self.phones else []),
                                                                                                *([f"{'1 row goes to a chart that was' if self.blind == 1 else f'{self.blind} rows go to charts that were'} here before, found by the number alone: the file has no names to check it with."] if self.blind else [])], "rows": len(self.rows), "head_row": self.head_row,
                "columns": [{"head": h, "field": (self.fields or [""] * len(self.heads))[i], "filled": filled[i], "ours": bf.ours(h), "grave": bool(bf.GRAVE.search(h)), "behind": getattr(self, "theirs", {}).get(i),
                             "example": next((r[i] for _, r, _ in self.cells if r and i < len(r) and r[i]), "")} for i, h in enumerate(self.heads)] if self.heads else [],
                "fields": [[k, label] for k, (label, _) in bf.FIELDS[self.kind].items()] if self.kind else [],
                "heads": {"ask": self.guess, "none": self.headless}, "names": getattr(self, "names", None), "dates": {"order": self.order, "example": some, "mixed": self.both}, "names_unclear": any("which is the last name?" in r.why for r in self.rows),
                "count": {k: count[k] for k in ("new", "here", "skip", "bad", "ask")}, "skipped": [{"why": w, "n": n} for w, n in why.most_common(50)],
                "waiting": [{"why": w, "n": n} for w, n in collections.Counter(r.why.split(": may be here")[0] if self.kind == "patients" else r.why for r in self.rows if r.out == "ask").most_common(20)],
                "first": [{"row": r.n, "as": shown(r)} for r in [r for r in self.rows if r.person and (r.made or r.out == "here")][:4]],
                "bad": [{"row": r.n, "why": r.why} for r in self.rows if r.out == "bad"][:SHOWN], "notes": [{"row": r.n, "why": "; ".join(r.notes)} for r in self.rows if r.notes][:SHOWN],
                "with_notes": sum(bool(r.notes) for r in self.rows), "said_none": len(self.said_none), "left": len(behind), "leftovers": bf.leftovers(behind, self.heads, self.order, getattr(self, "names", None)) if behind and self.heads else None}


def words_of(d: dt.date) -> str:
    return f"{d:%b} {d.day}, {d.year}"


def shown(r: Row) -> list[list[str]]:
    """A row as it was understood, in words that cannot be read two ways (Mar 4, 1950)."""
    p, out = r.person, []
    if p:
        out += [["Patient", f"{p['last_name']}, {p['first_name']}"], ["Birthday", words_of(p["dob"])]]
    for tab, d in r.made:
        if tab == "patients":
            plan = lambda k: " ".join(x for x in (d.get(f"{k}_payer_id"), d.get(f"{k}_member_id") and f"member {d[f'{k}_member_id']}", d.get(f"{k}_holder") and f"held by {d[f'{k}_holder']['first_name']} {d[f'{k}_holder']['last_name']} ({d[f'{k}_holder']['relation']})") if x)      # noqa: E731
            out += [[k, v] for k, v in (("Sex", d.get("sex")), ("Phone", d.get("phone")), ("E-mail", d.get("email")), ("Address", ", ".join(x for x in (d.get("address_line"), d.get("city"), d.get("state"), d.get("zip")) if x)),
                                        ("First insurer", plan("insurance")), ("Second insurer", plan("second")), ("Primary care doctor", d.get("primary_care_name")), ("Referring doctor", d.get("referring_name")), ("Language", d.get("language"))) if v]
        elif tab == "appointments":
            out += [["Booked", f"{d['at']:%a} {words_of(d['at'])}, {hours.clock(d['at'].strftime('%H:%M'))}"], ["Doctor", d["doctor"]], *([["Reason", d["reason"]]] if d["reason"] else [])]
        else:
            out.append([{"allergies": "Allergic to", "medications": "Medicine", "problems": "Diagnosis"}[tab], ", ".join(x for x in (
                d.get("substance") or d.get("name") or d.get("description"), d.get("code"), d.get("eye") if d.get("eye") != "NA" else "", d.get("reaction"), d.get("severity"), d.get("sig")) if x)])
    return out


# ---------- one patient's details ----------

class Asked:
    """The questions that concern many rows at once: which payer ID an insurer has, who a doctor is."""

    def __init__(self, conn, body: LookIn):
        self.conn, self.payers, self.doctors = conn, {}, {}
        self.said_payers, self.said_doctors = {_insurer(k): v for k, v in body.payers.items()}, body.doctors
        self.words, self.said_words = {}, body.words
        self.staff = conn.execute("SELECT user_id, full_name FROM users WHERE role = 'provider' AND disabled_at IS NULL ORDER BY full_name").fetchall()

    def word(self, topic: str, cell: str) -> str:
        """"on" or "over": what a status of the old system means. A word nobody has explained yet is a question, and its rows wait."""
        w = " ".join(re.sub(r"[()\[\]*:;,._-]+", " ", cell.lower()).split())
        for way, pattern in zip(("on", "over"), _WORDS.get(topic, ())):
            if pattern.fullmatch(w) or pattern.fullmatch(cell.lower().strip()):
                return way
        q = self.words.setdefault(f"{topic}:{w[:80]}", {"topic": topic, "word": cell[:300], "n": 0, "is": self.said_words.get(f"{topic}:{w[:80]}")})
        q["n"] += 1
        if not q["is"]:
            raise Waits(f'status "{cell[:60]}": what does it mean?' if topic in _WORDS else f"{cell}: afternoon?" if topic == "times" else f'"{cell[:60]}" is written beside it: does the booking stand?' if topic == "reasons" else f"{cell}: the same number?")
        return q["is"]

    def payer(self, name: str) -> str:
        k = _insurer(name)
        q = self.payers.setdefault(k, {"name": name, "n": 0, "payer_id": trim(self.said_payers.get(k, ""))})
        q["n"] += 1
        return q["payer_id"]

    def doctor(self, name: str):
        """Who this is here: chosen on the page, else the one doctor whose name holds the same words ("SMITH, JANE MD" is Dr. Jane Smith)."""
        q = self.doctors.get(name)
        if not q:
            ids = {u["user_id"] for u in self.staff}
            mine = self.said_doctors.get(name) if name in self.said_doctors else self._same(name)
            q = self.doctors[name] = {"name": name, "n": 0, "provider_id": mine if mine in ids else None}
        q["n"] += 1
        return q["provider_id"]

    def _same(self, name):
        if not name:
            return self.staff[0]["user_id"] if len(self.staff) == 1 else None
        parts = lambda t: {w for w in patients._split(t) if w not in {"dr", "md", "do", "od", "mr", "mrs", "ms", "phd", "facs", "doctor", "faao", "optometrist", "ophthalmologist"}}      # noqa: E731
        a, hits = parts(name), []
        for u in self.staff:
            b = parts(u["full_name"])
            short, long = sorted((a, b), key=len)
            if short and all(any(x == y or min(len(x), len(y)) == 1 and x[0] == y[0] for y in long) for x in short) and any(len(x) > 1 and x in long for x in short):
                hits.append(u["user_id"])
        return hits[0] if len(hits) == 1 else None


def person_of(row: Row, today) -> dict:
    get = row.get
    first, last = bf.names({k: trim(get(k)) for k in ("last", "first", "name", "middle", "suffix")}, row.file.names)
    if not said(get("dob")):
        raise Unread("there is no birthday")
    return {"first_name": first, "last_name": last, "dob": row.file.birthday(get("dob"), today), "phone": phone(row, []), "sex": SEX.get(said(get("sex")).lower(), "U")}


SEX = {"m": "M", "male": "M", "man": "M", "f": "F", "female": "F", "woman": "F"}


def phone(row: Row, notes: list) -> str | None:
    """The first number of the row that is one."""
    good = []
    for text in filter(None, map(said, row.all("phone"))):
        text = re.sub(r"^(\d{10,11})\.0+$", r"\1", text)      # out of Excel
        digits = re.sub(r"\D", "", text)
        if bf._DAMAGED.fullmatch(text) or len(digits) < 7 or len(text) > 40 or len(set(digits[-7:])) == 1:      # 000-000-0000
            notes.append(f'phone "{text[:60]}" is left out')
        elif not any(patients.same_phone(text, g) for g in good):
            good.append(text)
    if len(good) > 1 and notes is row.notes:
        row.file.phones += 1
    return good[0] if good else None


def details(row: Row, p: dict, asked: Asked, today) -> dict:
    """Everything else about a patient. What cannot be used is left out and named (row.notes); it does not keep the patient out."""
    get, notes, d = (lambda c: said(row.get(c))), row.notes, {"first_name": p["first_name"], "last_name": p["last_name"], "dob": p["dob"]}

    def put(column, field, most, label, check=None):
        v = get(field)
        if not v:
            return
        try:
            v = check(v) if check else v
            if len(v) > most:
                raise Unread(f'{label} "{v[:60]}..." is longer than {most} letters')
            d[column] = v
        except Unread as x:
            notes.append(f"{x} is left out" if "longer" not in str(x) else f"{x} and left out")

    sex = get("sex").lower()
    d["sex"] = SEX.get(sex, "U")
    if sex and d["sex"] == "U" and sex not in ("u", "x", "o", "other", "unspecified", "undifferentiated", "nonbinary", "non-binary"):
        notes.append(f'sex "{sex}" is left out')
    if v := phone(row, notes):
        d["phone"] = v
    put("email", "email", 120, "e-mail", lambda v: v if len(v) > 120 or re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", v) else _no(f'e-mail "{v[:60]}"'))
    if street := ", ".join(x for x in (get("address").replace("\n", ", "), get("address2")) if x):
        d["address_line"] = street if len(street) <= 200 else notes.append("the address is longer than 200 letters and left out")
    put("city", "city", 80, "city")
    put("state", "state", 2, "state", bf.state)
    put("zip", "zip", 10, "zip", lambda v: v.zfill(5) if re.fullmatch(r"\d{3,4}", v := re.sub(r"\.0$", "", v)) else v if len(v) <= 10 else f"{v[:5]}-{v[5:]}" if re.fullmatch(r"\d{9}", v) else _no(f'zip "{v[:60]}"'))      # 02139 out of Excel is 2139
    put("emergency_contact", "emergency", 200, "emergency contact")
    put("language", "language", 60, "language")
    need = get("interpreter").lower() or trim(row.get("interpreter")).lower()
    if need in _YES or need in _NO - {""}:
        d["needs_interpreter"] = need in _YES
    elif need and said(need):
        notes.append(f'interpreter "{need[:60]}" is left out')
    for column, field, label in (("primary_care_name", "pcp", "primary care doctor"), ("referring_name", "referring", "referring doctor")):
        put(column, field, 200, label, lambda v: v if len(v) > 1 else _no(f'"{v}"'))
    first, second = plan_of(row, "", d, asked, today), plan_of(row, "2", d, asked, today)
    for k, plan in (("insurance", first), ("second", second)):
        if plan:
            d |= {f"{k}_{x}": v for x, v in plan.items() if v}
    chart = {k: d.get(k) for k in insured.FIELDS}
    if wrong := insured.problem(chart, today):
        for k in ("payer_id", "member_id", "holder"):      # the second one goes first: it hangs on the first
            d.pop(f"second_{k}", None)
        notes.append(f"the second insurer is left out: {wrong}")
        if wrong := insured.problem({k: d.get(k) for k in insured.FIELDS}, today):
            for k in ("payer_id", "member_id", "holder"):
                d.pop(f"insurance_{k}", None)
            notes.append(f"the insurer is left out: {wrong}")
    return {k: v for k, v in d.items() if v is not None}


def _no(text):
    raise Unread(text)


def plan_of(row: Row, which: str, d: dict, asked: Asked, today) -> dict | None:
    """One insurer of a row: {payer_id, member_id, holder}. An insurer's name is not a payer ID, and a plan somebody else holds is never filed as the patient's own: then it is left out and said."""
    get, label = (lambda c: said(row.get(c + which))), "second insurer" if which else "insurer"
    payer, name, member = get("payer"), get("payer_name"), get("member")
    if bf._squash(name) in _NO_INSURER or bf._squash(payer) in _NO_INSURER:
        return None
    if not payer and not name:
        if member:
            row.notes.append(f'{label}: member number "{member[:60]}" without an insurer is left out')
        return None
    what = f'{label} "{name or payer}"'
    try:
        if bf._DAMAGED.fullmatch(member):
            raise Unread("the member number was shortened by Excel")
        if len(payer) > 80 or len(member) > 80:
            raise Unread("its number is longer than 80 letters")
        holder, relation = _holder(row, which, d, today), None
        payer = payer or asked.payer(name)
        if not payer:
            raise Unread("no payer ID was typed in for it")
        return {"payer_id": payer, "member_id": member, "holder": holder}
    except Unread as x:
        row.notes.append(f"{what} is left out: {x}")
        return None


def _insurer(name: str) -> str:
    """"AETNA" and "Aetna " are one, "Coventry" and "Coventry (First Health)" are two."""
    return re.sub(r"[\W_]", "", plain(name)) or name


def _holder(row: Row, which, d, today) -> dict | None:
    get = lambda c: said(row.get(c + which))      # noqa: E731
    word = bf._squash(trim(row.get("relation" + which)))
    relation = _RELATION.get(word)
    if word and not relation:
        raise Unread(f'"{row.get("relation" + which)}" does not say who holds it')
    if not word and (other := next((row.cells[i] for i in row.file.relations if _RELATION.get(bf._squash(row.cells[i]), "self" if not said(row.cells[i]) else "") != "self"), None)):
        raise Unread(f'the file says "{other[:40]}": who holds it? Say below what that column is')
    named = get("holder_last") or get("holder_name")
    if _RELATION.get(bf._squash(named).removesuffix("aspatient").removesuffix("asabove")) == "self" and relation in (None, "self"):      # "SELF" in the place of a name
        return None
    if not relation and not named:
        return None
    if not named and relation == "self":
        return None
    if not named:
        raise Unread(f"it is held by somebody else ({relation}), and the file does not say by whom")
    first, last = bf.names({"last": get("holder_last"), "first": get("holder_first"), "name": get("holder_name")}, row.file.names)
    who = {"first_name": first, "last_name": last}
    born = row.file.birthday(get("holder_dob"), today, "birthday of the holder", "holder_dob" + which) if get("holder_dob") else None
    if relation in (None, "self"):
        if patients.same_names(who, d) and born in (None, d["dob"]):
            return None
        if relation or patients.same_names(who, d):      # "self" beside another name, or a father of the same name
            raise Unread(f"the file says that the patient holds it, and names {first} {last}" + (f", born {words_of(born)}" if born else ""))
        raise Unread(f"it is held by {first} {last}, and the file does not say what the patient is to them")
    if not born:
        raise Unread(f"it is held by {first} {last}, and their birthday is missing")
    return {"relation": relation, **who, "dob": born.isoformat()}


# ---------- who is who ----------

FAMILY = "its number stands for two people"

class People:
    """Every patient the files speak of, and the charts that are here."""

    def __init__(self, conn):
        self.charts = {r["patient_id"]: r for r in conn.execute("SELECT * FROM patients WHERE clinic_id = current_clinic()").fetchall()}
        self.former = collections.defaultdict(list)
        for r in conn.execute("SELECT patient_id, first_name, last_name, dob FROM former_identities").fetchall():
            self.former[r["patient_id"]].append(r)
        joined = {j["other"]: j["kept"] for j in conn.execute("SELECT other, kept FROM chart_joins WHERE undone_at IS NULL").fetchall()}
        self.joined = joined
        self.bare = {b["name"] for b in conn.execute(      # lists of patients brought in without their numbers, and some of those have none to this day
            "SELECT f ->> 'name' AS name FROM bring_overs b, jsonb_array_elements(b.files) f WHERE b.undone_at IS NULL AND f ->> 'numbers' = 'none' AND EXISTS (SELECT 1 FROM brought_rows r WHERE r.bring_id = b.bring_id "
            "AND r.tab = 'patients' AND r.made AND r.key LIKE 'p:%' AND NOT EXISTS (SELECT 1 FROM brought_rows n WHERE n.chart = r.chart AND n.tab = 'patients' AND n.key LIKE 'n:%'))").fetchall()}
        self.keys, self.numbered = {}, set()
        for r in conn.execute("SELECT key, chart FROM brought_rows WHERE tab = 'patients' AND key !~ '^separated:'").fetchall():
            c = self.kept(r["chart"])
            self.keys[r["key"]] = c
            if r["key"].startswith("n:"):
                self.numbered.add(c)
        self.by = collections.defaultdict(set)
        for c in self.charts.values():
            for face in self.faces(c):
                for k in self.marks(face):
                    self.by[k].add(c["patient_id"])
        self.here: dict[str, dict] = {}                                        # key: a person of these files, or one brought before
        self.gone: dict[str, str] = {}                                         # key: why this patient is not brought in
        self.waits: set[str] = set()                                           # ... and those of them that only wait for an answer
        self.born = collections.defaultdict(list)                              # birthday: the persons of these files
        self.unclear = collections.defaultdict(list)                           # birthday: (name, why, waits) of those who are not brought in
        self.row, self.on = {}, {}                                             # (file, row) and chart: the person
        self.heads = {k.split(":")[1] for k in self.keys if k.startswith("n:")}      # which numbers of the old system patients are known by
        self.heads_now: set = set()                                            # ... and by which one in the lists of patients chosen now
        self.shown: set = set()                                                # charts that were here, and whose contents a note repeats: that is looking at them
        self.nameless = None                                                   # a list of patients without any number: then a number in another file is nobody's we know

    def kept(self, chart):
        while chart in self.joined:
            chart = self.joined[chart]
        return chart

    def faces(self, c):
        return [c, *({**f, "phone": c["phone"], "sex": c["sex"]} for f in self.former.get(c["patient_id"], []))]

    @staticmethod
    def marks(p) -> set:
        """What two charts of one person have in common, by the rules of patients.alike(): the birthday, the phone, or both names."""
        a, b = ("".join(patients._words(p[k])[0]) for k in ("first_name", "last_name"))
        a2, b2 = ("".join(w for w in patients._words(p[k])[0] if len(w) > 1) for k in ("first_name", "last_name"))
        return {p["dob"], patients.ten(p.get("phone"))[-7:], *(tuple(sorted(x)) for x in ((a, b), (a2, b2), (a, b2), (a2, b)))} - {""}

    def near(self, p) -> list[tuple[int, dict, str]]:
        """As patients.near(), for thousands at once: the charts that can already be this person, likeliest first."""
        ids = {i for k in (*self.marks(p), *patients.slips(p["dob"])) if len(self.by.get(k, ())) <= 50 for i in self.by[k]}      # the clinic's own number on hundreds of charts says nothing
        found = []
        for i in ids:
            best = max((patients.alike(p, f) for f in self.faces(self.charts[i])), key=lambda x: x[0])
            if best[0]:
                found.append((best[0], self.charts[i], best[1]))
        return sorted(found, key=lambda x: (-x[0], str(x[1]["patient_id"])))

    def surely(self, p, c) -> bool:
        """The same names and birthday, and nothing against it."""
        return any(patients.same_names(p, f) and p["dob"] == f["dob"] for f in self.faces(c)) and {p["sex"], c["sex"]} != {"M", "F"} and \
            (not patients.ten(p["phone"]) or not patients.ten(c["phone"]) or patients.same_phone(p["phone"], c["phone"]))


def key_of(p: dict) -> str:
    return "p:" + hashlib.sha256(json.dumps([plain(p["first_name"]), plain(p["last_name"]), p["dob"].isoformat()]).encode()).hexdigest()


def one(p, q) -> bool:
    return patients.same_names(p, q) and p["dob"] == q["dob"]


def face(p) -> str:
    return f"{p['first_name']} {p['last_name']}, born {words_of(p['dob'])}"


# ---------- the plan: what happens to every row ----------

ON_CHART = {   # what makes two entries of a list the same one
    "allergies": ("allergy_id", lambda d: (plain(d["substance"]), plain(d["reaction"] or ""), d["severity"] or "")),
    "medications": ("med_id", lambda d: (plain(d["name"]), d["eye"] or "NA", plain(d["sig"] or ""))),
    "problems": ("problem_id", lambda d: (d["code"] or "", plain(d["description"]), d["eye"] or "NA")),
}


class Plan:
    def __init__(self, conn, body: LookIn):
        if sum(len(f.data) for f in body.files) > MAX_BYTES * 4 // 3 + 80:
            raise HTTPException(413, "These files are larger than 30 MB together. Bring them in one after the other: the patients first.")
        self.conn, self.body, self.today = conn, body, db.today(conn)
        self.files = [File(i, f, self.today) for i, f in enumerate(body.files)]
        if sum(len(f.rows) for f in self.files) > bf.MAX_ROWS:
            raise HTTPException(413, f"These files have more than {bf.MAX_ROWS:,} rows together. Bring them in one after the other: the patients first, the others find them by their number.")
        self.asked, self.people, self.questions = Asked(conn, body), People(conn), []
        for f in self.files:
            if f.kind == "patients" and not f.stop:
                self._patients(f)
        self.old = self._on_charts()
        self.keys = {(r["tab"], r["key"].split(":")[0], self.people.kept(r["chart"])) for r in conn.execute("SELECT tab, key, chart FROM brought_rows WHERE tab NOT IN ('patients', 'patient_calls')").fetchall()}
        self.minute: dict = {}                                                  # (chart, time): what is booked there by these files
        self.entries: list[tuple[str, dict, dict, str]] = []                    # (table, person, what is stored, key)
        for f in sorted(self.files, key=lambda f: f.kind == "patients"):          # the lists inside a patient's row come last: a file of its own says more about the same allergy
            if not f.stop:
                for r in f.rows:
                    self._entries(f, r)
        self.state = hashlib.sha256(json.dumps([[f.sha, f.kind, f.stop, [[r.n, r.out, r.why, r.notes, r.person and self._name(r.person), r.made] for r in f.rows]] for f in self.files], default=str).encode()).hexdigest()

    @staticmethod
    def _name(p):
        return [p["key"], str(p["chart"]) if not p["new"] else "new", p["first_name"], p["last_name"]]

    # ---- persons

    def _patients(self, f: File):
        P, rows = self.people, []
        if not f.at["number"]:
            P.nameless = f.name
        P.heads |= {f.head(i) for i in f.at["number"]}
        P.heads_now |= {f.head(i) for i in f.at["number"]}
        for r in f.rows:
            if r.out:
                self._gone_too(r)
                continue
            p, ks = None, []
            try:
                ks = [f"n:{f.head(i)}:{bf.number(v)}" for i, v in r.numbers()]
                why = self._over(r)
                p = person_of(r, self.today) if not why or said(r.get("dob")) else None
                if why:
                    here = any(k in P.keys for k in ks) or p and key_of(p) in P.keys
                    r.left("bad" if here else "skip", why + (", but the chart from an earlier import stands here: look at it, and at its bookings" if here else ""))
                    self._gone(ks, p, why)
                else:
                    rows.append((r, ks or [key_of(p)], p))
            except Unread as x:
                r.left("ask" if isinstance(x, Waits) else "bad", str(x))
                self._gone_too(r, isinstance(x, Waits))
        # the same number for two people (a family's account number, or a slip): then nobody can say whose the allergies are
        by = collections.defaultdict(list)
        for r, ks, p in rows:
            for k in ks:
                by[k].append((r, p))
        two = {}
        for k, group in by.items():
            if other := next((q for r, q in group if not one(q, group[0][1])), None):
                two[k] = f"number {k.split(':', 2)[2]} stands for {face(group[0][1])} (row {group[0][0].n}) and for {face(other)}: is it a family's number?"
                P.gone[k] = FAMILY
        for r, ks, p in rows:
            good = [k for k in ks if k not in P.gone]
            if not good:      # with another number of their own they are told apart by that one
                r.left("bad", next((two[k] for k in ks if k in two), P.gone[ks[0]]))
                P.unclear[p["dob"]].append((p, r.why, False))
                continue
            self._patient(f, r, good, p)

    def _patient(self, f: File, r: Row, ks: list, p: dict):
        """One row that can be read: a new patient, one who is here, a second row of the same, or a question."""
        P = self.people
        known = {P.keys[k] for k in ks if P.keys.get(k) in P.charts}

        def refuse(out, why):
            r.left(out, why)
            self._gone(ks, p, "waits for an answer: may be here already" if out == "ask" else "its row in the list of patients cannot be used", out == "ask")
        mine = {id(q): q for q in [*(P.here[k] for k in ks if k in P.here), *(P.on[c] for c in known if c in P.on)]}
        if len(known) > 1 or len(mine) > 1:
            return refuse("bad", "the numbers of this row belong to two different patients")
        number = ks[0].split(":", 2)[2] if ks[0].startswith("n:") else ""
        if mine:
            who = next(iter(mine.values()))
            if not one(p, who) and not one(p, who["said"]):
                return refuse("bad", f"number {number} is {face(who)} in another file" if number else f"is {face(who)} in another row")
            return self._again(r, ks, p, who)
        chart = P.charts[next(iter(known))] if known else None
        if chart and P.keys.get(key_of(p)) != chart["patient_id"] and not any(one(p, x) for x in P.faces(chart)):
            P.shown.add(chart["patient_id"])
            return refuse("bad", f"number {number} was brought in before for {face(chart)}, and here it is {face(p)}. The same patient? Then correct the chart here first. Another old system? Then say that this column is not needed.")
        why = "here already: brought in before"
        if chart and ks[0].startswith("p:") and sum(P.surely(p, P.charts[i]) for i in P.by[p["dob"]]) > 1:      # two people of this name and birthday are here, and the row has no number
            chart = None
        if not chart:
            answer = self.body.answers.get(f"{f.i}:{r.n}")
            numbered = ks[0].startswith("n:")
            # Two numbers of one old system are two people, unless the names and the birthday are the same: that is somebody registered twice there, or two people. Nobody can know from here.
            twins = [("row:%s:%s" % q["row"], q, f"stands in row {q['row'][1]} of the file with another number" if numbered else f"stands in row {q['row'][1]} too") for q in P.born[p["dob"]] if one(p, q["said"]) or not numbered and patients.alike(p, q["said"])[0]]
            # A chart with another number of an old system is mostly another person. Only who looks like one person twice is asked about: a second practice counts its patients its own way.
            near = [x for x in P.near(p) if not (numbered and x[1]["patient_id"] in P.numbered) or any(patients.one_person(p, q) for q in P.faces(x[1]))]
            sure = [c for _, c, _ in near if P.surely(p, c) and not (numbered and c["patient_id"] in P.numbered) and c["patient_id"] not in P.on]
            choice = [*twins, *((str(c["patient_id"]), c, w + (", with another number of the old system" if numbered and c["patient_id"] in P.numbered else "")) for _, c, w in near)][:6]
            if choice and answer != "new":
                if twin := next((q for k, q, _ in twins if k == answer), None):
                    return self._again(r, ks, p, twin)
                chart = next((c for _, c, _ in near if str(c["patient_id"]) == answer), None) or (sure[0] if len(sure) == 1 and not twins else None)
                why = "has a chart here already"
                if not chart:
                    refuse("ask", "may be here already: " + "; ".join(f"{face(c)} ({w})" for _, c, w in choice[:3]))
                    self.questions.append((f, r, p, choice))
                    return
                if chart["patient_id"] in P.on:
                    return self._again(r, ks, p, P.on[chart["patient_id"]])
        r.person = who = {**p, "key": ks[0], "keys": [k for k in ks if k not in P.keys], "said": p, "new": not chart, "chart": chart["patient_id"] if chart else uuid.uuid4(), "row": (f.i, r.n)}
        who["details"] = details(r, p, self.asked, self.today)
        if chart:
            who |= {x: chart[x] for x in ("first_name", "last_name", "dob")}
            r.left("here", why)
            if self._differs(r, who["details"], chart, "the chart here is not changed, the file says"):
                P.shown.add(chart["patient_id"])
        else:
            r.out = "new"
            r.made.append(("patients", who["details"]))
        P.here.update(dict.fromkeys(ks, who))
        P.born[p["dob"]].append(who)
        P.on[who["chart"]] = who

    def _again(self, r, ks, p, who):
        """A second row of the same patient: one row per allergy, or a second insurer. Its lists count (_entries), the details of the first row stand."""
        P = self.people
        r.person = who
        r.left("skip", "the patient stands twice in the file")
        for k in ks:
            if k not in P.here:
                P.here[k] = who
                who["keys"] += [k] * (k not in P.keys)
        self._differs(r, details(r, p, self.asked, self.today), who["details"], "the patient's first row counts, this one says")

    def _gone(self, ks, p, why, waits=False):
        P = self.people
        for k in ks:
            P.gone.setdefault(k, why)
            if waits:
                P.waits.add(k)
        if p:
            P.unclear[p["dob"]].append((p, why, waits))

    def _gone_too(self, r, waits=False):
        """The entries of a patient whose row cannot be read must not go looking for somebody else."""
        why, ks, p = f"its patient (row {r.n} of {r.file.name}) {'waits for an answer' if waits else 'cannot be read'}", [], None
        for i, v in r.numbers():
            with contextlib.suppress(Unread):
                ks.append(f"n:{r.file.head(i)}:{bf.number(v)}")
        with contextlib.suppress(Unread):
            p = person_of(r, self.today)
        self._gone(ks, p, why, waits)

    def _over(self, r) -> str | None:
        for died in r.all("died"):
            if not no_day(died) and died.lower() != "f" and (re.search(r"\d", died) or died.lower() in _YES or self.asked.word("patients", died) == "over"):
                return "died, by the old system"
        for cell in (*r.all("status"), *r.all("active"), *r.unticked()):
            if (said(cell) or cell.lower() == "x") and self.asked.word("patients", cell) == "over":
                return f'"{cell.lower()[:40]}" in the old system'
        return None

    def _differs(self, r, new: dict, old: dict, words: str) -> list:
        """What the file says and the chart does not: named, never written over."""
        same = lambda k, a, b: patients.same_phone(a, b) or a == b if k == "phone" else a == b if not isinstance(a, str) else plain(a) == plain(str(b or ""))      # noqa: E731
        other = [k for k, v in new.items() if k not in ("first_name", "last_name", "dob") and not (k == "sex" and v == "U") and not same(k, v, old.get(k))]
        label = {"address_line": "address", "insurance_payer_id": "insurer", "insurance_member_id": "member number", "insurance_holder": "holder of the plan", "second_payer_id": "second insurer", "second_member_id": "second member number",
                 "second_holder": "holder of the second plan", "primary_care_name": "primary care doctor", "referring_name": "referring doctor", "needs_interpreter": "interpreter", "emergency_contact": "emergency contact"}
        if other:
            r.notes.append(f"{words}: " + ", ".join(f"{label.get(k, k)} {_plainly(new[k])}" for k in other))
        return other

    # ---- what belongs to them

    def _on_charts(self) -> dict:
        """What the charts these files speak of already have, whatever became of it: an allergy somebody took off as a mistake does not come back with the same file."""
        have = {t: collections.defaultdict(set) for t in (*ON_CHART, "appointments")}
        self.facts = {t: collections.defaultdict(list) for t in (*ON_CHART, "appointments")}
        for t, (_, same) in ON_CHART.items():
            for x in self.conn.execute(f"SELECT * FROM {t} WHERE clinic_id = current_clinic()").fetchall():
                have[t][x["patient_id"]].add(same(x))
                self.facts[t][x["patient_id"]].append(x)
        for x in self.conn.execute("SELECT a.patient_id, a.starts_at::timestamp AS at, a.status, a.reason, a.provider_id, u.full_name AS doctor FROM appointments a JOIN users u ON u.user_id = a.provider_id WHERE a.starts_at::date >= current_date").fetchall():
            have["appointments"][x["patient_id"]].add(x["at"])
            self.facts["appointments"][x["patient_id"]].append(x)
        return have

    def _here(self, t, who, d) -> tuple[list, list]:
        """What the chart already says about the same thing, in whatever words: (what stands, what somebody ended here)."""
        if who["new"]:
            return [], []
        eyes = lambda a, b: a == b or {a or "NA", b or "NA"} & {"NA", "OU"}      # noqa: E731
        if t == "problems":
            alike = lambda x: eyes(x["eye"], d["eye"]) and (d["code"] and d["code"][0] not in "RTYZ" and x["code"] == d["code"] or plain(x["description"]) == plain(d["description"]))      # noqa: E731
        elif t == "medications":
            alike = lambda x: eyes(x["eye"], d["eye"]) and med_list.drugs(x["name"]) == med_list.drugs(d["name"])      # noqa: E731
        else:
            bare = lambda s: re.sub(r"\b(?:allerg(?:y|ic|ies)|to|drugs?)\b", " ", s, flags=re.I)      # noqa: E731
            alike = lambda x: med_list.drugs(bare(x["substance"])) == med_list.drugs(bare(d["substance"]))      # noqa: E731
        found = [x for x in self.facts[t][who["chart"]] if alike(x)]
        stands = [x for x in found if (x["removed_at"] is None if t == "allergies" else x["status"] == "active")]
        return stands, [x for x in found if x not in stands]

    def _whose(self, f: File, r: Row) -> dict:
        """The patient a row of the other files belongs to: by number, and then the name must agree; else by name and birthday, if there is only one."""
        P = self.people
        named = bool(trim(r.get("last")) or trim(r.get("name")))
        first = last = None
        if named:
            first, last = bf.names({k: trim(r.get(k)) for k in ("last", "first", "name", "middle", "suffix")}, f.names)
        dob = f.birthday(r.get("dob"), self.today) if said(r.get("dob")) else None
        ks, wrong = self._numbers(f, r)
        if ks and P.nameless and not any(k in P.here for k in ks):
            ks, wrong = [], f'the patients in "{P.nameless}" have no number, so nobody can say whose this is: export that list with their numbers'
        if ks:
            shown_ = " / ".join(k.split(":", 2)[2] for k in ks)
            if bad := next((k for k in ks if k in P.gone and not ((P.gone[k] == FAMILY or k.startswith("n:account")) and any(P.here.get(o) or self._known(o) for o in ks if o not in P.gone and not o.startswith("n:account")))), None):      # an account number is a family's: beside the patient's own number it does no harm
                raise (Waits if bad in P.waits else Unread)(f"patient number {shown_}: {P.gone[bad]}")
            found = {w["chart"]: w for k in ks if k not in P.gone for w in [P.here.get(k) or self._known(k)] if w}
            if len(found) > 1:
                raise Unread(f"the numbers {shown_} belong to two different patients")
            if not found:
                raise Unread(f"there is no patient with the number {shown_}, neither in these files nor brought in before")
            if P.bare and not named and not dob and not any(k in P.here for k in ks):
                raise Unread(f'patient number {shown_}: the patients of "{sorted(P.bare)[0]}" came without their numbers, so the number alone may mean one of them. Choose this file together with the list of patients that has the numbers')
            who = next(iter(found.values()))
            names = [who, who.get("said", who), *(P.faces(P.charts[who["chart"]]) if not who["new"] else [])]
            as_before = named and dob and not who["new"] and P.keys.get(key_of({"first_name": first, "last_name": last, "dob": dob})) == who["chart"]      # somebody said so at an earlier import
            if not as_before and (named and not any(min(patients._names({"first_name": first, "last_name": last}, x)) for x in names) or dob and not any(dob == x["dob"] for x in names)):
                P.shown |= set() if who["new"] else {who["chart"]}
                raise Unread(f"patient number {shown_} is {face(who)}, but this row says " + ", ".join(x for x in (named and f"{first} {last}", dob and f"born {words_of(dob)}") if x))
            f.blind += not who["new"] and not named and not dob
            return who
        if not named or not dob:
            raise Unread(wrong or "there is neither a patient number nor a name with a birthday")
        p = {"first_name": first, "last_name": last, "dob": dob, "phone": None, "sex": "U"}
        if out := next((x for x in P.unclear.get(dob, ()) if one(p, x[0])), None):
            raise (Waits if out[2] else Unread)(f"{face(p)}: {out[1]}")
        found = {x["chart"]: x for x in P.born.get(dob, []) if one(p, x["said"]) or one(p, x)}
        if c := P.charts.get(P.keys.get(key_of(p))):
            found.setdefault(c["patient_id"], self._as_person(c, key_of(p)))
        for i in P.by.get(dob, ()):
            c = P.charts[i]
            if any(one(p, x) for x in P.faces(c)):
                found.setdefault(i, self._as_person(c, None))
        if len(found) != 1:
            raise Unread(f"there are {len(found)} patients named {face(p)}, and no number says which" if found else f"there is no patient {face(p)}, neither in these files nor here")
        return next(iter(found.values()))

    @staticmethod
    def _readable(r: Row):
        with contextlib.suppress(Unread):
            return [(i, v) for i, v in r.numbers() if bf.number(v)]
        return []

    def _numbers(self, f: File, r: Row) -> tuple[list[str], str]:
        """The numbers of a row that name a patient. A file may hold two ("Patient ID", "MRN"): only those the patients are known by count, never one against the other."""
        got, heads = r.numbers(), self.people.heads
        if not got:
            return [], ""
        ks = []
        for i, v in got:
            h = f.head(i)
            hit = next((x for x in (h, f"{bf.head_of(f.heads[i])}/{bf._squash(f.heads[i])}") if x in heads), None)
            if hit:
                ks.append(f"n:{hit}:{bf.number(v)}")
        now = self.people.heads_now
        other = bool(now and ks) and not any(k.split(":", 2)[1] in now for k in ks)      # an earlier practice's kind of number, while the patients chosen now are known by another one
        if other and f.clash is None:      # and that practice has a patient of one of these numbers: whose is meant?
            f.clash = any(self._known(f"n:{k.split(':', 2)[1]}:{bf.number(v)}") for k in ks for row in f.rows for _, v in self._readable(row))
        clash = other and f.clash
        if not other and (ks or not heads):
            return ks or [f"n:{f.head(i)}:{bf.number(v)}" for i, v in got], ""
        heads = now or heads
        if len(heads) == 1 and len(f.at["number"]) == 1 and "/" not in next(iter(heads)):      # "Patient ID" there, "MRN" here: each file has one number, so it is the same one, and the page says so. An account number may be another one.
            mine, theirs = f.head(got[0][0]), next(iter(heads))
            pair = f'"{f.heads[got[0][0]]}" in {f.name} and {_NUMBER[theirs]} of the patients'
            if clash or "id" not in (mine, theirs) and {mine, theirs} & {"account", "external", "person"} and not (trim(r.get("last")) or trim(r.get("name"))):
                if self.asked.word("numbers", pair) == "over":
                    if clash:
                        return ks, ""
                    raise Unread(f'"{f.heads[got[0][0]]}" is another number than {_NUMBER[theirs]} of the patients')
            f.taken = pair
            return [f"n:{next(iter(heads))}:{bf.number(got[0][1])}"], ""
        return [], f'"{f.heads[got[0][0]]}" is not one of the numbers the patients are known by. Say below which column is, or export the patients with this number.'

    def _as_person(self, c, k):
        return {**{x: c[x] for x in ("first_name", "last_name", "dob", "phone", "sex")}, "key": k, "new": False, "chart": c["patient_id"], "keys": [], "details": {}}

    def _known(self, k):
        c = self.people.charts.get(self.people.keys.get(k))
        return self._as_person(c, k) if c else None

    def _entries(self, f: File, r: Row):
        if f.kind == "patients":      # the list columns of a patient's row
            if not r.person:
                if any(said(r.get(t)) for t in ON_CHART):
                    r.notes.append("with the lists that stand in this row")
                return
            for t, field in (("allergies", "substance"), ("medications", "drug"), ("problems", "description")):
                for x in _list(said(r.get(t))) or [""] * bool(trim(r.get(t))):
                    if t == "allergies" and not x:
                        continue
                    try:
                        for d, note in entry(t, lambda c, x=x, field=field: x if c == field else "", f.said_none):
                            if d:
                                self._add(r, t, d)
                                r.notes += [note] * bool(note)
                    except Unread as e:
                        r.notes.append(f"{e}: not brought in")
            return
        if r.out:
            return
        try:
            if kin := next((r.cells[i] for i in f.kin if said(r.cells[i]) and _RELATION.get(bf._squash(r.cells[i])) != "self"), None):
                raise Unread(f'it says "{kin[:40]}": is this about the patient, or about somebody of the family?')
            r.person = self._whose(f, r)
            if f.kind == "appointments":
                self._booking(f, r)
                return
            if why := over(r, f.kind, self.asked):
                stands = []
                with contextlib.suppress(Unread):
                    stands = [x for d, _ in entry(f.kind, r.get, []) if d for x in self._here(f.kind, r.person, d)[0]]
                if stands:
                    raise Unread(f'{why}, but it stands on the chart here ({_named(stands[0])}): look at the chart')
                r.left("skip", why)
                return
            for d, note in entry(f.kind, r.get, f.said_none):
                if d:
                    self._add(r, f.kind, d)
                    r.notes += [note] * bool(note)
                elif not r.out:
                    r.left("skip", note)
        except Unread as x:
            r.person, r.made = None, []
            r.left("ask" if isinstance(x, Waits) else "bad", str(x))

    def _add(self, r: Row, t: str, d: dict, content=None):
        who = r.person
        same = content or ON_CHART[t][1](d)
        key = hashlib.sha256(json.dumps([t, same], default=str).encode()).hexdigest()
        mine = self.old[t][who["chart"]]
        listed = r.file.kind == "patients"      # one of the lists inside a patient's row: that row keeps its own answer
        bare = t == "allergies" and not d["reaction"] and not d["severity"] and any(x[0] == same[0] for x in mine)      # "Penicillin" beside "Penicillin, hives"
        known = (t, key, who["chart"]) in self.keys
        stands, ended = self._here(t, who, d) if t != "appointments" and not known else ([], [])
        if known or bare or same in mine and not (ended and not stands):
            if not listed and r.out != "new":
                r.left("here", "stands on the chart already, or was taken off there" if not who["new"] else "stands twice in the files")
            return
        if t != "appointments":
            if ended and not stands or stands and t != "allergies":      # an allergy is rather listed twice than once too little
                self.people.shown.add(who["chart"])
                r.notes.append(f"not brought in, the chart here says: {_named((stands or ended)[0])}" + ("" if stands else f" was taken off here ({(ended[0].get('stopped_reason') or ended[0].get('ended_reason') or ended[0].get('removed_reason') or 'ended')[:80]})"))
                if not listed and r.out != "new":
                    r.left("here", "stands on the chart in other words" if stands else "was ended on the chart here")
                return
        mine.add(same)
        self.keys.add((t, key, who["chart"]))
        self.entries.append((t, who, d, f"{key}:{who['chart']}"))
        r.made.append((t, d))
        if not listed:
            r.out, r.why = "new", ""

    def _booking(self, f: File, r: Row):
        text = bf.start_of(said(r.get("day")))
        if not text:
            raise Unread("there is no day")
        bare, own = bf.split_time(text)
        try:
            day = f.day("day", bare, "visit")
        except Unread as x:
            raise Unread(f'day "{text}" {x}') from None
        if day < self.today - dt.timedelta(days=1):
            own_day = bf.split_time(bf.begins(said(r.get("time"))))
            if own_day[1] and re.search(r"\d", own_day[0]) and (ways := self._ways(f, own_day[0])) and day not in ways and max(ways).year > 1970:      # the day it was booked, and the day of the visit beside its time
                raise Unread(f'"{r.get("time")}" is another day than {words_of(day)}')
            r.left("skip", "the day is over")
            return
        name = trim(r.get("doctor"))

        def word(v):
            try:
                return self.asked.word("appointments", v)
            except Waits:
                self.asked.doctor(name)      # both questions at once: the second must not appear only after the first is answered
                raise
        off = next((v for v in r.all("off") if not no_day(v) and (re.search(r"\d", v) or v.lower() in _YES or word(v) == "over")), None) \
            or next((v for v in r.all("status") if said(v) and word(v) == "over"), None)
        at = why = None
        try:
            at = self._time(f, r, day, own)
        except Unread as x:
            why = x
        if off:
            if any(x["status"] == "scheduled" and (x["at"] == at or not at and x["at"].date() == day) for x in self.facts["appointments"][r.person["chart"]]):
                raise Unread(f'"{off[:40]}" in the old system, but it stands on the schedule here: look at it there')
            r.left("skip", f'"{off.lower()[:40]}" in the old system')
            return
        doctor = self.asked.doctor(name)
        if why:
            raise why
        if at.date() < self.today:
            r.left("skip", "the day is over")
            return
        if at.date() > self.today + dt.timedelta(days=366 * 5):
            raise Unread(f'day "{text}" is more than five years ahead')
        if not doctor:
            raise Waits(f'no doctor is chosen for "{name}"' if name else "the file names no doctor, and none is chosen")
        reason, note = said(r.get("reason")), said(r.get("note"))
        both = "; ".join(x for x in (reason, note) if x)
        if len(both) > 200:
            r.notes.append("reason or note is longer than 200 letters, the end is cut off")
            both = both[:200]
        if gone := next((x for x in (reason, note) if _CALLED_OFF.search(re.sub(r"\bcxl\b", " ", x, flags=re.I) if _LINKING.search(x) else x)), None):
            if self.asked.word("reasons", gone) == "over":
                r.left("skip", f'"{gone[:60]}" in the old system')
                return
        d = {"at": at, "provider_id": doctor, "doctor": next(u["full_name"] for u in self.asked.staff if u["user_id"] == doctor), "reason": both or None}
        there = self.minute.setdefault((r.person["chart"], at), (doctor, both))
        if there != (doctor, both):
            raise Unread(f'another booking of the same patient stands at the same minute{f" ({there[1]})" if there[1] else ""}')
        if here := next((x for x in self.facts["appointments"][r.person["chart"]] if x["at"] == at and x["status"] == "scheduled"), None):
            if here["provider_id"] != doctor or both and plain(both) != plain(here["reason"] or ""):
                self.people.shown.add(r.person["chart"])
                r.notes.append(f'the booking here stays as it is: {here["doctor"]}{", " + here["reason"] if here["reason"] else ""}')
        self._add(r, "appointments", d, content=at)
        if r.out == "new" and (other := sorted(x["at"] for x in self.facts["appointments"][r.person["chart"]] if x["status"] == "scheduled")):
            r.notes.append(f"this patient has a booking here on {words_of(other[0])}, {hours.clock(other[0].strftime('%H:%M'))}: was it moved?")

    def _ways(self, f, text) -> list[dt.date]:
        """The day beside a time, in the order of the file's days, or both ways when that column names its months otherwise (2027-04-07)."""
        order, out, why = f.ways.get("day", (None, False))[0], [], None
        for o in (order,) if order in ("mdy", "dmy") else ("mdy", "dmy"):
            try:
                out.append(bf.day(text, o, False, self.today, "visit"))
            except Unread as x:
                why = x
        if not out:
            raise why
        return out

    def _time(self, f, r, day, own) -> dt.datetime:
        """The clinic's clock at the beginning of the visit."""
        parts, words = own, r.get("day")
        if t := bf.start_of(said(r.get("time"))):
            bare, inside = bf.split_time(t)      # some systems write a whole date into the time column too
            try:
                if inside and re.search(r"\d", bare):
                    if not any(d == day or d.year in (1899, 1900, 1970) for d in self._ways(f, bare)):
                        raise Unread(f"is another day than {words_of(day)}")
                    parts = inside
                else:
                    parts = bf.clock(t)
                if own and bf.time_of(own) not in (dt.time(0), bf.time_of(parts)):
                    raise Unread(f'is not the time that stands beside the day ("{words}")')
            except Unread as x:
                raise Unread(f'time "{t}" {x}') from None
            words = t
        if not parts:
            raise Unread("there is no time")
        try:
            time = bf.time_of(parts)
        except Unread as x:
            raise Unread(f'time "{words}" {x}') from None
        if not parts[3] and not parts[4] and 1 <= time.hour <= 6 and not f.by_24:      # 2:30: the afternoon, most likely, but somebody has to say so
            if self.asked.word("times", AFTERNOON) == "over":
                raise Unread(f'time "{words}": AM or PM?')
            time = time.replace(hour=time.hour + 12)
        at = dt.datetime.combine(day, time)
        if parts[4]:      # 2026-12-30T15:30:00Z: the clinic's own clock says something else
            try:
                at = dt.datetime.fromisoformat(f"{at.isoformat()}{'+00:00' if parts[4].upper() == 'Z' else parts[4]}").astimezone(self.conn.info.timezone).replace(tzinfo=None)
            except (ValueError, OverflowError):
                raise Unread(f'time "{words}" is not a time that can be read') from None
        if (zone := bf.zone_of(words) or bf.zone_of(r.get("day"))) and (here := at.replace(tzinfo=self.conn.info.timezone).tzname()) and here[0] != zone:
            raise Unread(f'time "{words}" names another time zone than the clinic\'s ({here}): write the times of the clinic into the file')
        if not (at.hour or at.minute):
            raise Unread("there is no time")
        if at.hour < 5:
            raise Unread(f'time "{words}" is {hours.clock(at.strftime("%H:%M"))}, in the night')
        return at

    # ---- for the page

    def bookings(self):
        return [(who, d) for t, who, d, _ in self.entries if t == "appointments"]

    def made(self) -> dict:
        n = collections.Counter(t for t, *_ in self.entries)
        matched = sum(bool(self.learned(p)) for p in self.people.on.values() if not p["new"])
        return {"patients": sum(p["new"] for p in self.people.on.values()), **{t: n[t] for t in ("appointments", "allergies", "medications", "problems")}, **({"matched": matched} if matched else {})}

    def learned(self, p) -> list[str]:
        """What is now known about a chart that was here: its numbers in the old system, and that "Kathy" of the file is Katherine here. Then nobody is asked again."""
        other = key_of(p["said"])
        known = self.people.keys.get(other) == p["chart"] or any(one(p["said"], x) for x in self.people.faces(self.people.charts[p["chart"]]))
        return [*dict.fromkeys(k for k in p["keys"] if k.startswith("n:")), *([] if known or other in self.people.keys else [other])]

    def answer(self) -> dict:
        known = hours.load(self.conn)
        odd = sum(bool(hours.odd(known, d["at"], d["provider_id"])[0]) for _, d in self.bookings())
        urgent = [{"patient": f"{w['first_name']} {w['last_name']}", "at": f"{words_of(d['at'])}, {hours.clock(d['at'].strftime('%H:%M'))}", "reason": d["reason"]} for w, d in self.bookings() if d["reason"] and call_words.strongest(d["reason"])]
        audit.read(self.conn, "patients", [*(c for *_, near in self.questions[:SHOWN] for _, c, _ in near if c.get("patient_id")), *({"patient_id": i} for i in sorted(self.people.shown))], "patient_id")
        return {"files": [f.view(self.today) for f in self.files], "made": self.made(), "onto": len({w["chart"] for _, w, *_ in self.entries if not w["new"]}),
                "payers": sorted(self.asked.payers.values(), key=lambda q: (-q["n"], q["name"])), "doctors": [{**q, "provider_id": q["provider_id"] and str(q["provider_id"])} for q in sorted(self.asked.doctors.values(), key=lambda q: -q["n"])],
                "providers": [{"user_id": str(u["user_id"]), "full_name": u["full_name"]} for u in self.asked.staff],
                "ask": [{"key": f"{f.i}:{r.n}", "row": r.n, "file": f.name, "name": f"{p['first_name']} {p['last_name']}", "dob": p["dob"].isoformat(), "phone": p["phone"], "charts": [
                    {"patient_id": k, "name": f"{c['first_name']} {c['last_name']}", "dob": c["dob"].isoformat(), "phone": c["phone"], "why": w} for k, c, w in near]} for f, r, p, near in self.questions[:SHOWN]],
                "words": [{"key": k, **q} for k, q in sorted(self.asked.words.items(), key=lambda x: -x[1]["n"])], "asking": len(self.questions), "closed": odd, "urgent": urgent[:SHOWN], "state": self.state}


def _named(x: dict) -> str:
    return '"' + ", ".join(str(v) for v in (x.get("substance") or x.get("name") or x.get("description"), x.get("eye") if x.get("eye") != "NA" else None, x.get("sig")) if v) + '"'


_NUMBER = {"mrn": "the MRN", "chart": "the chart number", "account": "the account number", "external": "the external ID", "person": "the person number", "id": "the patient ID"}


def _plainly(v) -> str:
    return f"{v['first_name']} {v['last_name']}" if isinstance(v, dict) else "needed" if v is True else "not needed" if v is False else f'"{v}"'


# ---------- routes ----------

ADMIN = Depends(auth.require_role("admin"))


@app.post("/bring-over/look", dependencies=[ADMIN])
def look(body: LookIn, conn=conn_for):
    """How these files are understood, and what bringing them in would do. Stores nothing."""
    return Plan(conn, body).answer()


@app.post("/bring-over", status_code=201, dependencies=[ADMIN])
def bring_in(body: BringIn, user=Depends(auth.current_user), conn=conn_for):
    """Stores what look() showed, all of it or nothing. 409 with the new picture when the charts, or the day, have changed since."""
    patients.one_at_a_time(conn)      # registering waits: nobody makes a chart for one of these patients meanwhile
    plan = Plan(conn, body)
    if plan.state != body.state:
        raise HTTPException(409, {"code": "changed", "message": "The charts here have changed since these files were read, so this press brought nothing in. This is how it looks now.", "look": plan.answer()})
    made = plan.made()
    if not any(made.values()):
        raise HTTPException(409, "There is nothing new in these files, so nothing was brought in.")
    bring = conn.execute("INSERT INTO bring_overs (files, made) VALUES (%s, %s) RETURNING bring_id, brought_at", (
        Jsonb([{"name": f.name, "kind": f.kind, "rows": len(f.rows), "new": sum(r.out == "new" for r in f.rows), "sha256": f.sha, **({"numbers": "none"} if f.kind == "patients" and not f.at["number"] else {})} for f in plan.files]), Jsonb(made))).fetchone()
    rows, notes, noted = collections.defaultdict(list), [], set()
    note = lambda tab, key, row_id, chart, mine: notes.append({"bring_id": bring["bring_id"], "tab": tab, "key": key, "row_id": row_id, "chart": chart, "made": mine})      # noqa: E731
    for p in {id(p): p for p in plan.people.here.values()}.values():
        if p["new"]:
            rows["patients"].append({"patient_id": p["chart"], **p["details"]})
        keys = [k for k in (dict.fromkeys(p["keys"]) if p["new"] else plan.learned(p)) if k not in noted]      # two people of one name and birthday share a key without a number: it is the first one's, and the next file asks
        noted.update(keys)
        for n, k in enumerate(keys):
            note("patients", k, p["chart"], p["chart"], p["new"] and not n)
    calls, known = [], collections.defaultdict(list)
    for x in conn.execute(f"SELECT c.patient_id, c.words, c.said FROM patient_calls c LEFT JOIN appointments a ON a.appointment_id = c.appointment_id {_NEWEST} WHERE c.urgent AND {_WAITS} AND c.patient_id = ANY(%s)",
                          ([p["chart"] for t, p, *_ in plan.entries if t == "appointments" and not p["new"]],)).fetchall():
        known[x["patient_id"]].append(x)
    for t, p, d, key in plan.entries:
        i = uuid.uuid4()
        if t == "appointments":
            rows[t].append({"appointment_id": i, "patient_id": p["chart"], "provider_id": d["provider_id"], "starts_at": d["at"], "reason": d["reason"]})
            if d["reason"] and (words := call_words.strongest(d["reason"])) and not any(set(words) <= set(x["words"]) and not sides(d["reason"]) - sides(x["said"]) for x in known[p["chart"]]):
                # "sudden loss of vision", booked for next week in the old system: a doctor sees it now, unless the same words wait on their list already. Only what cannot wait: every "red eye" of 3,000 bookings would bury it
                calls.append({"call_id": uuid.uuid4(), "patient_id": p["chart"], "said": d["reason"] if len(d["reason"]) > 2 else f'"{d["reason"]}"', "urgent": True, "words": words, "appointment_id": i, "taken_by": user["sub"]})
        else:
            rows[t].append({ON_CHART[t][0]: i, "patient_id": p["chart"], **d, "source": SOURCE, **({"erx_status": "n/a"} if t == "medications" else {})})
        note(t, key, i, p["chart"], True)
    for c in calls:
        note("patient_calls", str(c["call_id"]), c["call_id"], c["patient_id"], True)
    for t in ("patients", "allergies", "medications", "problems", "appointments"):
        _store(conn, t, rows[t])
    _store(conn, "patient_calls", calls)
    _store(conn, "brought_rows", notes)
    onto = {p["chart"] for t, p, *_ in plan.entries if t in ("allergies", "problems") and not p["new"]}
    for r in conn.execute("SELECT DISTINCT patient_id FROM tasks WHERE status = 'open' AND kind = 'clinical' AND role = 'technician' AND patient_id = ANY(%s)", (list(onto),)).fetchall():
        _reminders_met(conn, user, r["patient_id"])      # an allergy said at a visit, whose reminder waits, has just come with the file
    audit.event(conn, "ADMIN", "bring_overs", bring["bring_id"], {"brought_over": made})
    return {"bring_id": bring["bring_id"], "made": made, "left": sum(r.out in ("bad", "ask", "skip") or bool(r.notes) for f in plan.files for r in f.rows)}


def _store(conn, table: str, rows: list[dict]):
    """Thousands of rows in a few statements. Which columns are written is decided here, not by the file; a column no row fills keeps its default."""
    cols = sorted({c for r in rows for c in r})
    defaults = {"sex": "'U'"} if table == "patients" else {}
    for n in range(0, len(rows), 2000):
        part = json.dumps(rows[n:n + 2000], default=lambda x: x.isoformat() if isinstance(x, (dt.date, dt.datetime)) else str(x), ensure_ascii=False)
        conn.execute(f"INSERT INTO {table} (clinic_id, {', '.join(cols)}) SELECT current_clinic(), {', '.join(f'coalesce(x.{c}, {defaults[c]})' if c in defaults else f'x.{c}' for c in cols)} "
                     f"FROM jsonb_populate_recordset(NULL::{table}, %s::jsonb) x", (part,))


@app.get("/bring-over", dependencies=[ADMIN])
def imports(conn=conn_for):
    """What was brought in, newest first."""
    return conn.execute("SELECT b.bring_id, b.files, b.made, b.brought_at, u.full_name AS brought_by, b.undone_at, b.undone_reason, b.kept, w.full_name AS undone_by FROM bring_overs b "
                        "JOIN users u ON u.user_id = b.brought_by LEFT JOIN users w ON w.user_id = b.undone_by ORDER BY b.brought_at DESC LIMIT 100").fetchall()


class TakeBack(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: required_text(3, 300)
    keep: list[UUID] = Field([], max_length=bf.MAX_ROWS)      # the charts the administrator was told stay, because somebody has worked on them


@app.post("/bring-over/{bring_id}/take-back", dependencies=[ADMIN])
def take_back(bring_id: UUID, body: TakeBack, conn=conn_for):
    """Everything of this import is gone again. 409 with the charts somebody has worked on since; sent again with them in `keep`, those stay as they are and the others go."""
    patients.one_at_a_time(conn)
    b = conn.execute("SELECT brought_at, undone_at FROM bring_overs WHERE bring_id = %s", (bring_id,)).fetchone()
    if not b:
        raise HTTPException(404, "import not found")
    if b["undone_at"]:
        raise HTTPException(409, "This import was taken back already.")
    charts = lambda which: {r["chart"] for r in conn.execute("SELECT chart FROM brought_rows WHERE bring_id = %s", (which,)).fetchall()}      # noqa: E731
    mine = charts(bring_id)
    for later in conn.execute("SELECT bring_id, brought_at FROM bring_overs WHERE undone_at IS NULL AND brought_at > %s ORDER BY brought_at DESC", (b["brought_at"],)).fetchall():
        if mine & charts(later["bring_id"]):
            raise HTTPException(409, f"A later import ({words_of(later['brought_at'].astimezone(conn.info.timezone))}) brought more for the same patients. Take that one back first.")
    worked = [r["w"] for r in conn.execute("SELECT w FROM bring_worked_on(%s) w", (bring_id,)).fetchall()]
    if set(worked) - set(body.keep):
        some = audit.read(conn, "patients", conn.execute(      # a chart that was joined into another one since is named by the one that is left
            "SELECT patient_id, first_name, last_name, dob FROM patients WHERE patient_id = ANY(%s) OR patient_id IN (SELECT kept FROM chart_joins WHERE other = ANY(%s) AND undone_at IS NULL) ORDER BY last_name, first_name LIMIT 20",
            (worked, worked)).fetchall(), "patient_id")
        raise HTTPException(409, {"code": "worked_on", "message": f"Somebody has worked on {len(worked)} of these charts since.", "keep": [str(w) for w in worked],
                                  "some": [{"patient_id": str(p["patient_id"]), "name": f"{p['first_name']} {p['last_name']}", "dob": p["dob"].isoformat()} for p in some]})
    try:
        conn.execute("SELECT bring_undo(%s, %s, %s)", (bring_id, body.reason, worked))
    except (psycopg.errors.CheckViolation, psycopg.errors.ForeignKeyViolation, psycopg.errors.DeadlockDetected):
        raise HTTPException(409, "Somebody has begun to work on one of these charts just now. Nothing was taken back: press again.") from None
    audit.event(conn, "ADMIN", "bring_overs", bring_id, {"taken_back": True, "kept": len(worked)})
    return {"kept": len(worked)}
