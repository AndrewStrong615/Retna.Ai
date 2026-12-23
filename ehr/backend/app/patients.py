"""One chart per person: finding a patient, the question before a second chart is made, and correcting a wrong name, birthday or sex (migration 040).

Two charts for one person are wrong care: the allergy stands on the one nobody opens. Two charts that already exist cannot be joined yet."""
import datetime as dt
import re
from typing import Literal
from uuid import UUID

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, db
from .textcheck import required_text

LIMIT = 50
Name = required_text(1, 100)

# What the front desk needs to tell two people apart, and the patient's own doctor (the last one who saw them, else the last one booked) for the next booking.
ROW = ("p.patient_id, p.clinic_id, p.first_name, p.last_name, p.dob, p.sex, p.phone, p.language, p.needs_interpreter, "
       "ARRAY(SELECT DISTINCT c.first_name || ' ' || c.last_name FROM patient_corrections c WHERE c.patient_id = p.patient_id "
       "  AND (c.first_name, c.last_name) <> (p.first_name, p.last_name)) AS former_names, "
       "(SELECT user_id FROM users u WHERE u.role = 'provider' AND u.disabled_at IS NULL AND u.user_id = coalesce("
       "  (SELECT provider_id FROM encounters e WHERE e.patient_id = p.patient_id AND e.status <> 'cancelled' ORDER BY date_of_service DESC, created_at DESC LIMIT 1), "
       "  (SELECT provider_id FROM appointments a WHERE a.patient_id = p.patient_id ORDER BY starts_at DESC LIMIT 1))) AS provider_id ")


# ---------- search ----------

ISO = re.compile(r"(?<!\w)(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?!\w)")
US = re.compile(r"(?<!\w)(\d{1,2})\s*[-/.]\s*(\d{1,2})\s*[-/.]\s*(\d{4}|\d{2})(?!\w)")
EIGHT = re.compile(r"(?<!\w)(\d{2})(\d{2})(\d{4})(?!\w)")          # 01221960: a birthday typed without strokes, or a phone number being typed
NUMBER = re.compile(r"(?<!\w)\+?[\d(][\d\s().+-]*(?!\w)")


def _dates(y, m, d, today) -> list[dt.date]:
    """The birthdays that can be meant: 60 is 1960, 22 is 1922 or 2022, and a first number over 12 is the day."""
    years = [int(y)] if len(y) == 4 else [1900 + int(y), 2000 + int(y)]
    m, d = (int(d), int(m)) if int(m) > 12 else (int(m), int(d))
    out = []
    for year in years:
        try:
            out.append(dt.date(year, m, d))
        except ValueError:
            pass
    return [x for x in out if x <= today]


def read_query(q: str, today: dt.date) -> dict:
    """{"words", "dates": one list of possible days per date typed, "numbers": digits of a phone number}. Everything typed has to fit."""
    dates, numbers, eight = [], [], []

    def take(rx, order):
        def one(m):
            dates.append(_dates(*(m[i] for i in order), today))
            return " "
        return lambda text: rx.sub(one, text)
    q = take(US, (3, 1, 2))(take(ISO, (1, 2, 3))(q))

    def number(m):
        digits = re.sub(r"\D", "", m[0])
        e = EIGHT.fullmatch(m[0].strip())
        eight.append((digits, _dates(e[3], e[1], e[2], today))) if e else numbers.append(digits[1:] if len(digits) == 11 and digits[0] == "1" else digits)
        return " "
    q = NUMBER.sub(number, q)
    return {"words": [w for w in re.split(r"[\s,;]+", q) if re.search(r"\w", w)], "dates": dates, "numbers": numbers, "eight": eight}


DIGITS = "regexp_replace(coalesce(p.phone, ''), '\\D', '', 'g')"


def search(conn, q: str) -> list[dict]:
    """Any part of a name in any order (a former name too), a birthday, a phone number, or several of them together. Names that START with what was typed first."""
    want = read_query(q[:200], db.today(conn))
    if q.strip() and not any(want.values()):
        return []
    if any(len(n) < 3 for n in want["numbers"]):       # "1", "12": a number still being typed fits everybody
        return []
    where, args = ["p.clinic_id = current_clinic()"], {}
    like = lambda w: re.sub(r"([\\%_])", r"\\\1", w)      # noqa: E731
    for n, w in enumerate(want["words"][:8]):
        args[f"w{n}"] = like(w)
        where.append(f"(p.name_key LIKE '%%' || plain_name(%(w{n})s) || '%%' OR p.patient_id IN (SELECT c.patient_id FROM patient_corrections c "
                     f"WHERE plain_name(c.first_name || ' ' || c.last_name) LIKE '%%' || plain_name(%(w{n})s) || '%%'))")
    for n, days in enumerate(want["dates"]):
        args[f"d{n}"] = days
        where.append(f"p.dob = ANY(%(d{n})s::date[])")
    for n, digits in enumerate(want["numbers"]):
        args[f"n{n}"] = digits
        where.append(f"{DIGITS} LIKE '%%' || %(n{n})s || '%%'")
    for n, (digits, days) in enumerate(want["eight"]):
        args |= {f"e{n}": digits, f"f{n}": days}
        where.append(f"({DIGITS} LIKE '%%' || %(e{n})s || '%%' OR p.dob = ANY(%(f{n})s::date[]))")
    begins = " AND ".join(f"(p.name_key LIKE plain_name(%(w{n})s) || '%%' OR p.name_key LIKE '%% ' || plain_name(%(w{n})s) || '%%')" for n in range(len(want["words"][:8])))
    return conn.execute(f"SELECT {ROW} FROM patients p WHERE {' AND '.join(where)} ORDER BY {f'({begins}) DESC, ' if begins else ''}lower(p.last_name), lower(p.first_name), p.dob "
                        f"LIMIT {LIMIT if q.strip() else 100}", args).fetchall()


# ---------- the same person? ----------

NICKNAMES = [set(g.split()) for g in """
abigail abby|albert al bert|alexander alex sandy|alexandra alex sandra|andrew andy drew|anthony tony|barbara barb babs|benjamin ben benny|catherine katherine kathryn cathy kathy kate katie kay
charles charlie chuck|christina christine chris tina|christopher chris|cynthia cindy|daniel dan danny|david dave|deborah debra deb debbie|donald don donnie|dorothy dot dottie|edward ed eddie ted
eleanor ellie nell|elizabeth liz beth betty eliza lisa libby|eugene gene|frances fran|francis frank|francisco paco pancho|frederick fred|gerald jerry|gregory greg|guadalupe lupe|harold hal harry
henry hank harry|james jim jimmy jamie|janet jan|jeffrey jeff|jennifer jen jenny|jessica jess|john jack johnny jon|jonathan jon|jose pepe|joseph joe joey|joshua josh|judith judy|kenneth ken kenny
lawrence larry|leonard leo len lenny|margaret maggie meg peggy marge|matthew matt|michael mike mick|nancy nan|nicholas nick|pamela pam|patricia pat patty tricia trish|patrick pat|peter pete
philip phillip phil|raymond ray|rebecca becky|richard rich rick dick|robert bob rob bobby robbie bert|ronald ron ronnie|samuel sam|sandra sandy|stephen steven steve|susan sue suzanne|theodore ted
theresa teresa terry|thomas tom tommy|timothy tim|victoria vicky|vincent vince|walter walt|william bill will billy willie liam""".replace("\n", "|").split("|") if g]


def typos(a: str, b: str, most: int) -> int:
    """How many wrong, missing, extra or swapped letters lie between two names; `most` + 1 when there are more."""
    if abs(len(a) - len(b)) > most:
        return most + 1
    before, row = [], list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        older, before, row = before, row, [i]
        for j, y in enumerate(b, 1):
            c = min(before[j] + 1, row[j - 1] + 1, before[j - 1] + (x != y))
            if i > 1 and j > 1 and x == b[j - 2] and a[i - 2] == y:
                c = min(c, older[j - 2] + 1)
            row.append(c)
    return min(row[-1], most + 1)


def _name(a: str, b: str) -> int:
    """2 the same, 1 can be the same (a typing slip, a short form, half of a double name), 0 another name. Both through plain_name."""
    if not a or not b:       # "-" or "." where nobody knew the name
        return 0
    if a == b:
        return 2
    short, long = sorted((a, b), key=len)
    if len(short) == 1:
        return int(long.startswith(short))
    if len(short) >= 3 and (long.startswith(short) or long.endswith(short)):
        return 1
    if any(a in g and b in g for g in NICKNAMES):
        return 1
    most = 0 if len(short) < 3 else 1 if len(short) < 7 else 2
    return int(typos(a, b, most) <= most)


def slips(day: dt.date) -> set[dt.date]:
    """The birthdays one typing slip away: one wrong digit, two swapped digits, day and month swapped, the day before or after."""
    s = f"{day:%m%d}{day.year:04d}"
    ways = {s[:i] + c + s[i + 1:] for i in range(8) for c in "0123456789"} | {s[:i] + s[i + 1] + s[i] + s[i + 2:] for i in range(7)} | {s[2:4] + s[:2] + s[4:]}
    out = {day + dt.timedelta(n) for n in (-1, 1) if dt.date.min < day < dt.date.max}
    for w in ways:
        try:
            out.add(dt.date(int(w[4:]), int(w[:2]), int(w[2:4])))
        except ValueError:
            pass
    return out - {day}


def ten(phone) -> str:
    d = re.sub(r"\D", "", phone or "")
    d = d[1:] if len(d) > 10 and d[0] == "1" else d
    return d[:10] if len(d) >= 10 else d if len(d) == 7 else ""


def alike(a: dict, b: dict) -> tuple[int, str]:
    """How much speaks for these two being one person, and why, in words for the front desk; (0, "") = no reason to ask. a, b: key (first, last), dob, phone.
    One thing in common is ordinary (a family shares a name and a phone, in a clinic of thousands someone shares the birthday), so two are needed. A name one letter
    off with a birthday far off is not asked about: in a clinic of 10,000 that was every 50th new patient, and Mary Williams is not Mark Williams."""
    first, last = _name(a["key"][0], b["key"][0]), _name(a["key"][1], b["key"][1])
    swapped = min(_name(a["key"][0], b["key"][1]), _name(a["key"][1], b["key"][0]))
    if swapped > min(first, last):
        first = last = swapped
    day = 2 if a["dob"] == b["dob"] else 1 if b["dob"] in slips(a["dob"]) else 0
    phone = bool(ten(a["phone"]) and ten(a["phone"]) == ten(b["phone"]))
    if not ((day == 2 and (first or last or phone)) or (day == 1 and ((first and last) or phone)) or (phone and first) or (first == last == 2)):
        return 0, ""
    says = ["same name" if first == last == 2 else "nearly the same name" if first and last else "same first name" if first == 2 else "same last name" if last == 2 else "",
            "same birthday" if day == 2 else "birthday almost the same" if day else "", "same phone" if phone else ""]
    return first + last + day + 2 * phone, ", ".join(s for s in says if s)


def _of(chart: dict) -> dict:
    return {"key": tuple(chart["name_key"].split(" ")), "dob": chart["dob"], "phone": chart["phone"]}


def near(conn, who: dict, besides: dict | None = None) -> list[dict]:
    """The charts that can already be this person, likeliest first. besides = the chart being corrected: only charts that come closer to it are named, the
    others were a question when it was made."""
    plain = conn.execute("SELECT plain_name(%s) AS f, plain_name(%s) AS l", (who["first_name"], who["last_name"])).fetchone()
    new = {"key": (plain["f"], plain["l"]), "dob": who["dob"], "phone": who.get("phone")}
    rows = conn.execute(
        f"SELECT {ROW}, p.name_key FROM patients p WHERE p.clinic_id = current_clinic() AND p.patient_id IS DISTINCT FROM %(besides)s AND (p.dob = ANY(%(days)s) "
        f"OR (%(phone)s <> '' AND {DIGITS} LIKE '%%' || %(phone)s || '%%') OR split_part(p.name_key, ' ', 1) IN (%(f)s, %(l)s) OR split_part(p.name_key, ' ', 2) IN (%(f)s, %(l)s))",
        {"besides": besides and besides["patient_id"], "days": [who["dob"], *slips(who["dob"])], "phone": ten(who.get("phone")), **plain}).fetchall()
    out = []
    for r in rows:
        points, why = alike(new, _of(r))
        if points and not (besides and alike(_of(besides), _of(r))[0] >= points):
            out.append((-points, r["last_name"], r["first_name"], {**shown(r), "why": why}))
    out.sort(key=lambda x: x[:3])
    return audit.read(conn, "patients", [x[3] for x in out[:10]], "patient_id")


def as_json(rows):
    return [{k: str(v) if isinstance(v, (UUID, dt.date)) else v for k, v in r.items()} for r in rows]


def one_at_a_time(conn):
    """Registering and correcting wait for each other within a clinic: a double click, or two desks with the same person, is asked about too."""
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('patients:' || current_clinic(), 0))")


def born(conn, day: dt.date):
    if not dt.date(1900, 1, 1) <= day <= db.today(conn):
        raise HTTPException(422, "check the birthday: it is in the future or before 1900")


# ---------- a wrong name, birthday or sex ----------

from .main import FRONT, app, check_eligibility, conn_for  # noqa: E402

FIELDS = ("first_name", "last_name", "dob", "sex")


class Identity(BaseModel):
    model_config = ConfigDict(extra="forbid")
    first_name: Name
    last_name: Name
    dob: dt.date
    sex: Literal["M", "F", "U"]


class Correction(Identity):
    was: Identity                     # what the screen showed: a correction someone else made meanwhile is never undone in silence
    reason: required_text(3, 300)
    confirm: bool = False             # the questions of the 409 were answered with yes


@app.post("/patients/{patient_id}/correct", dependencies=[Depends(auth.require_role(*FRONT))])
def correct(patient_id: UUID, body: Correction, conn=conn_for):
    """The old values stay on file (patient_corrections). Signed notes, letters that have gone and claims that were sent are not touched; what is written or sent
    from now on carries the new ones. 409 with `different_person` (next to nothing is left of who this chart was) and / or `possible_duplicates` unless confirmed."""
    one_at_a_time(conn)
    p = conn.execute("SELECT * FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (patient_id,)).fetchone()
    if not p:
        raise HTTPException(404, "patient not found")
    audit.read(conn, "patients", [p], "patient_id")
    new, was = body.model_dump(include=set(FIELDS)), body.was
    if (p["first_name"].strip(), p["last_name"].strip(), p["dob"], p["sex"] or "U") != (was.first_name, was.last_name, was.dob, was.sex):
        raise HTTPException(409, "Someone else has changed this patient's details meanwhile. Nothing was saved: look at them again.")
    who = lambda x: [x[k] for k in FIELDS[:3]]      # noqa: E731
    if new == {**{k: p[k] for k in FIELDS}, "sex": p["sex"] or "U"}:
        raise HTTPException(422, "nothing is different from what is on file")
    if who(new) != who(p):
        born(conn, body.dob)
        keys = conn.execute("SELECT plain_name(%s) AS a, plain_name(%s) AS b", (body.first_name, body.last_name)).fetchone()
        other = not alike({"key": (keys["a"], keys["b"]), "dob": body.dob, "phone": None}, {**_of(p), "phone": None})[0]
        same = near(conn, {**new, "phone": p["phone"]}, besides=p)
        if (other or same) and not body.confirm:
            raise HTTPException(409, {"message": "Look again before this is saved.", "different_person": other, "possible_duplicates": as_json(same)})
    conn.execute("SELECT set_config('app.correction_reason', %s, true)", (body.reason,))
    p = conn.execute("UPDATE patients SET first_name = %(first_name)s, last_name = %(last_name)s, dob = %(dob)s, sex = %(sex)s WHERE patient_id = %(id)s RETURNING *",
                     {**new, "id": patient_id}).fetchone()
    # today's insurance check asked the payer about the old name and birthday: ask again, so nobody has to think of it
    insurance = None
    if p["insurance_payer_id"] and conn.execute("SELECT 1 FROM eligibility_checks WHERE patient_id = %s AND checked_at::date = current_date LIMIT 1", (patient_id,)).fetchone():
        try:
            with conn.transaction():
                insurance = "active" if check_eligibility(conn, patient_id)["active"] else "not active"
        except HTTPException:
            insurance = "could not be checked"
    return {**shown(p), "insurance": insurance}


def shown(p: dict) -> dict:
    p.pop("name_key", None)      # only for comparing
    return p


def corrections(conn, patient_id) -> list[dict]:
    return audit.read(conn, "patient_corrections", conn.execute(
        "SELECT c.*, u.full_name AS corrected_by_name FROM patient_corrections c LEFT JOIN users u ON u.user_id = c.corrected_by WHERE c.patient_id = %s "
        "ORDER BY c.corrected_at DESC", (patient_id,)).fetchall(), "correction_id")


# ---------- a time that is taken ----------

def also_then(conn, appointment: dict) -> list[dict]:
    """Who else has (nearly) this time with this doctor. Said, never refused: clinics put two patients in one place on purpose. Asked after
    booking, so it also tells what another desk booked while this one was typing."""
    return audit.read(conn, "patients", conn.execute(
        "SELECT p.patient_id, p.first_name, p.last_name, a.starts_at FROM appointments a JOIN patients p USING (patient_id, clinic_id) WHERE a.provider_id = %(provider_id)s "
        "AND a.appointment_id <> %(appointment_id)s AND a.status NOT IN ('cancelled', 'no-show', 'left') "
        "AND a.starts_at > %(starts_at)s::timestamptz - interval '20 minutes' AND a.starts_at < %(starts_at)s::timestamptz + interval '20 minutes' ORDER BY a.starts_at",
        appointment).fetchall(), "patient_id")
