"""The glasses prescription, written from the signed refraction (migration 047).

Nobody types it twice: when the note holds glasses numbers for both eyes, the signing window asks with the numbers beside it, and one press writes the prescription, which prints with the
take-home page. It is never answered in advance. A first version wrote it by itself unless the note said something against it, by a whitelist of harmless words; its reviewer walked past that
with 152 of 167 ordinary dictations ("Hold the prescription until the sugars settle.", "Those are for his brother."). Whether glasses are to be made is not in the words. Left open: staff ask.

After signing the row stays. The signing physician can add a corrected one, with a reason, or withdraw it: the newest row counts. When the note is corrected after the prescription was
written, the page does not print it until the physician has said that it still stands: nobody can tell from words alone whether "OD and OS were swapped" is about it.
"""
import datetime as dt
import hashlib
import re
from typing import Annotated
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import AfterValidator, BaseModel, ConfigDict, model_validator

from . import audit, refraction
from .textcheck import required_text

VALID_DAYS = 365                  # from the day of the exam. Some states allow two years for glasses; one is allowed everywhere
# Words that may be a glasses power, in a plan or a letter: quarter steps with or without a sign (not a percentage, a dose or decibels), "minus 2", "plano". It decides whether a sentence about them
# stands beside, and whether a letter that has gone is sent again
POWERS = re.compile(r"(?<![\d.])\d{1,2}\.(?:00|25|50|75)(?!\d|\s*(?:%|percent|mm|m[gl]\b|db\b))|(?<![\w.])[+\-\u2212\u2013]\s?\d{1,2}(?:\.5)?(?![\d.%]|\s*(?:db|weeks?|months?|days?|years?|times|mm|m[gl])\b)"
                    r"|\b(?:plus|minus)\s+(?:\d|one\b|two\b|three\b|four\b|five\b|six\b|seven\b|eight\b|nine\b|ten\b|point\b|half\b)|\bplano\b", re.I)
Line = Annotated[str, AfterValidator(refraction.tidy)]


class Seen(BaseModel):
    """The numbers the signing window showed, and the physician's answer: write it, none today, or not answered."""
    model_config = ConfigDict(extra="forbid")
    od: str
    os: str
    on: bool | None


class Corrected(BaseModel):
    model_config = ConfigDict(extra="forbid")
    od: Line | None = None
    os: Line | None = None
    withdrawn: bool = False
    reason: required_text(3, 300)
    was: UUID | None              # the prescription that stood on the screen (None: there was none)
    note_version: int             # the newest version of the note on the screen: a correction made meanwhile must have been seen

    @model_validator(mode="after")
    def _both(self):
        if not self.withdrawn and not (self.od and self.os):
            raise ValueError("a glasses prescription needs both eyes; for an eye that cannot be corrected write balance")
        return self


def offer(measured: dict, technician: dict) -> dict | None:
    """The numbers signing this note can make a prescription of, and the eyes whose number nobody but the technician has written. None: there are none for one of the two eyes.
    measured: the refraction as it will be signed; technician: what is on file."""
    lines = {}
    for e, f in refraction.FIELDS.items():
        try:
            lines[e] = refraction.tidy(measured[f]) if (measured.get(f) or "").strip() else None
        except ValueError:                                  # signing refuses it anyway
            return None
    if not all(lines.values()):
        return None
    return {"od": lines["OD"], "os": lines["OS"], "technician": [e for e, f in refraction.FIELDS.items() if lines[e] == technician.get(f)]}


def eye(line: str) -> dict:
    x = refraction.parse(line)
    out = {"balance": True} if x.balance else {"sph": x.sphere, "cyl": x.cyl or None, "axis": x.axis, "add": x.add, "prism": [list(p) for p in x.prism] or None}
    return {k: v for k, v in out.items() if v is not None}


def signed_eye(line: str | None) -> dict | None:
    """The same for what stands in a signed note. None: no numbers, or a wording from before a rule (a balance lens with an add)."""
    try:
        return eye(line) if line else None
    except ValueError:
        return None


def write(conn, user, encounter_id, exam_day, od: str, os: str, reason: str | None = None) -> dict:
    return conn.execute("INSERT INTO prescriptions (clinic_id, encounter_id, kind, od, os, expires_on, written_by, reason) VALUES (current_clinic(), %s, 'glasses', %s, %s, %s, %s, %s) RETURNING *",
                        (encounter_id, Jsonb(eye(od)), Jsonb(eye(os)), exam_day + dt.timedelta(days=VALID_DAYS), user["sub"], reason)).fetchone()


def plain(e: dict) -> dict:
    """The stored numbers of one eye without what says nothing: rows from before migration 047 have "cyl": 0."""
    return {k: v for k, v in e.items() if k in ("sph", "prism", "balance") or k == "add" and v or k in ("cyl", "axis") and e.get("cyl")}


def withdraw(conn, user, row: dict, reason: str) -> dict:
    od, os = plain(row["od"]), plain(row["os"])
    return conn.execute("INSERT INTO prescriptions (clinic_id, encounter_id, kind, od, os, expires_on, written_by, reason, withdrawn) SELECT current_clinic(), encounter_id, 'glasses', %s, %s, least(%s, date_of_service + 365), %s, %s, true FROM encounters WHERE encounter_id = %s RETURNING *",
                        (Jsonb(od), Jsonb(os), row["expires_on"], user["sub"], reason, row["encounter_id"])).fetchone()


def of_visit(conn, encounter_id) -> dict | None:
    """The glasses prescription of a visit: the newest row."""
    return conn.execute("SELECT * FROM prescriptions WHERE encounter_id = %s AND kind = 'glasses' ORDER BY created_at DESC, rx_id LIMIT 1", (encounter_id,)).fetchone()


def held(conn, row: dict) -> bool:
    """The note was corrected after this prescription was written, and the physician has not said since whether it still stands. What /glasses adds to the note is older than the row it writes."""
    return bool(conn.execute("SELECT 1 FROM notes WHERE encounter_id = %s AND kind = 'amendment' AND version > %s LIMIT 1", (row["encounter_id"], row["note_version"] or 0)).fetchone())


def none_needed(conn, encounter_id) -> bool:
    """The physician left the question open at signing and said afterwards that no prescription is needed."""
    return bool(conn.execute("SELECT 1 FROM notes WHERE encounter_id = %s AND kind = 'amendment' AND content ->> 'glasses' = 'none' LIMIT 1", (encounter_id,)).fetchone())


# The later signed visits of this patient at which glasses were measured or prescribed, and whether their prescription stands (None: there is none).
_LATER = """SELECT v.encounter_id, v.date_of_service AS on, v.signed_at, (SELECT NOT r.withdrawn AND r.note_version IS NOT NULL FROM prescriptions r WHERE r.encounter_id = v.encounter_id AND r.kind = 'glasses' ORDER BY r.created_at DESC, r.rx_id LIMIT 1) AS stands
  FROM encounters v LEFT JOIN clinical_findings f USING (encounter_id) WHERE v.patient_id = %s AND v.status IN ('signed', 'billed') AND (v.date_of_service, v.signed_at) > (%s, %s)
  AND (f.refraction_od IS NOT NULL OR f.refraction_os IS NOT NULL OR EXISTS (SELECT 1 FROM prescriptions r WHERE r.encounter_id = v.encounter_id AND r.kind = 'glasses')) ORDER BY v.date_of_service DESC, v.signed_at DESC"""


def later(conn, e) -> list[dict]:
    return conn.execute(_LATER, (e["patient_id"], e["date_of_service"], e["signed_at"])).fetchall()


def standing(conn, e, row, today) -> dict:
    """Does this prescription of the signed visit `e` print? One answer for the page, the signed note and the chart. `state` None: it does; else why not, `on` the day of it and `visit` the one it speaks of."""
    after = [] if row["withdrawn"] else later(conn, e)
    newer = next((v for v in after if v["stands"]), None)
    again = next((v for v in after if v["signed_at"] > row["created_at"]), None)      # measured again since the physician last said that this one is right
    state, on, visit = (("withdrawn", row["created_at"].date(), None) if row["withdrawn"] else ("newer", newer["on"], newer["encounter_id"]) if newer else ("expired", row["expires_on"], None) if row["expires_on"] < today
                        else ("again", again["on"], again["encounter_id"]) if again else ("unsigned", None, None) if row["note_version"] is None      # typed on an open visit before migration 047: nobody signed it
                        else ("held", None, None) if held(conn, row) else (None, None, None))
    return {"state": state, "on": on, "visit": visit}


def line(e: dict) -> str:
    """The stored numbers of one eye, written the way they are typed."""
    if e.get("balance"):
        return "balance"
    return str(refraction.Lens(e["sph"], e.get("cyl") or 0.0, e.get("axis"), e.get("add"), tuple((a, b) for a, b in e.get("prism") or [])))


def last(conn, visit) -> dict | None:
    """The newest signed glasses numbers before this visit, as they stand now: a prescription corrected after signing takes the place of the note's numbers."""
    was = refraction.last(conn, visit)
    row = was and of_visit(conn, was["encounter_id"])
    if not row:
        return was
    now = {**was, "amended": held(conn, row)}
    if row["withdrawn"]:
        return {**now, "od": line(row["od"]), "os": line(row["os"]), "corrected": "the prescription was withdrawn later"}
    if row["reason"] and (plain(row["od"]), plain(row["os"])) != tuple(signed_eye(was[k]) for k in ("od", "os")):
        return {**now, "od": line(row["od"]), "os": line(row["os"]), "corrected": "corrected after signing"}
    return now


def _cells(eye: dict) -> list[str]:
    """Sphere, cylinder, axis, prism, add, as an optician reads them."""
    if eye.get("balance"):
        return ["Balance lens", "\u2013", "\u2013", "\u2013", "\u2013"]
    power = lambda v: f"{float(v):+.2f}"
    return [power(eye["sph"]) if eye["sph"] else "Plano", power(eye["cyl"]) if eye.get("cyl") else "", f"{int(eye['axis']):03d}" if eye.get("cyl") else "",
            ", ".join(f"{a:g} {b}" for a, b in eye.get("prism") or []), power(eye["add"]) if eye.get("add") else ""]


_WHY = {      # for the person who prints the page
    "withdrawn": "The glasses prescription of this visit was withdrawn by the doctor on {on}: do not give it out. If the patient has a copy, tell them not to use it.",
    "newer": "There is a newer glasses prescription, of the visit on {on}: give the patient that one.",
    "expired": "The glasses prescription of this visit expired on {on} and is not printed any more.",
    "again": "Glasses were measured again on {on}, and that visit has no glasses prescription. So this older one is not printed. Ask the physician which one is right.",
    "unsigned": "A glasses prescription was typed at this visit before it was signed, and it is not printed. Ask the physician to open the signed visit and press \u201cStill right\u201d or correct it.",
    "held": "The note was corrected after the glasses prescription was written, so it is not printed. Ask the physician to open the signed visit and press \u201cStill right\u201d or correct it."}


def sheet(conn, e, day, today, shown=True) -> tuple[dict | None, list[str]]:
    """The prescription as it prints with the take-home page of this signed visit, and what the person who prints it has to know. `state` is not None: it does not print."""
    row = of_visit(conn, e["encounter_id"])
    if not row:
        asked = conn.execute("SELECT content -> 'glasses' AS g FROM notes WHERE encounter_id = %s AND kind = 'signed' ORDER BY version DESC LIMIT 1", (e["encounter_id"],)).fetchone()
        g = asked and asked["g"]
        open_ = g and g.get("od") and g.get("os") and g.get("prescribed") is None and not later(conn, e) and not none_needed(conn, e["encounter_id"])
        return None, ["Glasses were measured at this visit, and the doctor did not say whether a prescription is to be written. Ask before the patient leaves: after an eye exam for glasses they must get it without asking."] if open_ else []
    if shown:
        audit.read(conn, "prescriptions", [row], "rx_id")
    now = standing(conn, e, row, today)
    before = conn.execute("SELECT od, os FROM prescriptions WHERE encounter_id = %s AND kind = 'glasses' AND rx_id <> %s", (e["encounter_id"], row["rx_id"])).fetchall()
    f = conn.execute("SELECT refraction_od, refraction_os FROM clinical_findings WHERE encounter_id = %s", (e["encounter_id"],)).fetchone() or {}
    mine = (plain(row["od"]), plain(row["os"]))
    moved = any((plain(x["od"]), plain(x["os"])) != mine for x in before) or (signed_eye(f.get("refraction_od")), signed_eye(f.get("refraction_os"))) != mine
    # numbers that must not be used stand nowhere on this page, not even in its data
    eyes = None if now["state"] else [["Right eye (OD)", *_cells(row["od"])], ["Left eye (OS)", *_cells(row["os"])]]
    return ({"state": now["state"], "rx": str(row["rx_id"]), "key": hashlib.sha256(repr([sorted(x.items()) for x in mine]).encode()).hexdigest()[:12], "visit": now["visit"] and str(now["visit"]), "eyes": eyes, "until": day(row["expires_on"]), "written": day(row["created_at"].date()) if row["reason"] else None, "replaces": bool(before), "moved": moved, "notes": row["notes"]},
            [_WHY[now["state"]].format(on=now["on"] and day(now["on"]))] if now["state"] else [])


def pages(conn, e) -> list[dict]:
    """What this patient's pages said about glasses, in the order they were printed or (`told`) the front desk was asked to tell them: `own` of the visit `e`, `later` of a later one."""
    return conn.execute("SELECT s.kind, s.encounter_id = %s AS own, (v.date_of_service, v.signed_at) > (%s, %s) AS later, s.content -> 'glasses' AS g FROM visit_summaries s JOIN encounters v USING (encounter_id, clinic_id) "
                        "WHERE s.patient_id = %s ORDER BY s.made_at", (e["encounter_id"], e["date_of_service"], e["signed_at"], e["patient_id"])).fetchall()


def news(before: list[dict], now: dict | None) -> bool:
    """Has the patient to hear something about the glasses of this visit? `before`: pages(); `now`: its sheet. A sheet is given only on paper; "do not use it" can be said on the phone; a page that lacked the sheet
    because the note was corrected says nothing."""
    if not now or now["state"] in ("held", "unsigned"):                      # held: nobody knows yet that their paper is wrong
        return False
    paper = said = rx = None                                                 # numbers of the last sheet on paper; numbers last heard of (None: "withdrawn"); the prescription that was last printed, or told to stand
    replaced = False                                                         # they got glasses of a later visit since
    for r in before:
        x = r["g"] or {"state": "none"}
        if not r["own"]:
            replaced = replaced or r["later"] and x["state"] in (None, "held")
        elif x["state"] is None:
            paper, said, rx, replaced = x.get("key") if r["kind"] == "printed" else paper, x.get("key"), x.get("rx"), False
        elif x["state"] in ("held", "unsigned"):                             # the task they were called for named no numbers any more: only the paper is sure
            said, rx = said and (paper or said), None
        elif x["state"] != "none":
            replaced = replaced or x["state"] == "newer"
            said, rx = None if x["state"] == "withdrawn" or said is None else x.get("key"), None
            paper = None if x["state"] == "withdrawn" else paper               # they were told not to use it: from then on it is no paper that counts
    if now["state"] is None:
        return replaced or rx != now["rx"] and any(r["own"] for r in before) and (paper != now["key"] or said != now["key"])      # a page of this visit that was never printed will have the sheet
    return said is not None and (now["state"] == "withdrawn" or said != now["key"])


def visits(conn, patient_id) -> list:
    """Every visit of this patient with a glasses prescription: when one is changed or withdrawn, an older one may count again."""
    return [r["encounter_id"] for r in conn.execute("SELECT DISTINCT r.encounter_id FROM prescriptions r JOIN encounters e USING (encounter_id, clinic_id) WHERE e.patient_id = %s AND r.kind = 'glasses' AND e.status IN ('signed', 'billed')", (patient_id,))]
