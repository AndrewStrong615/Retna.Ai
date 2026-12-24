"""When the clinic is open, and when a doctor is away (migration 052). The administrator enters it once, on the Balances page. The booking form
(web/lib/hours.ts, the same rules: tests/hours_cases.json holds both to them) offers only free times inside it. Any other time can still be booked, for a
patient in need: the answer says why it is unusual, never "no". Patients who are booked on a day that is closed afterwards are listed for the front desk."""
import datetime as dt
import re
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from . import audit, auth, db
from .main import FRONT, RETURN_OF, app, conn_for

USUAL = {"days": [None, *[["09:00", "17:00"]] * 5, None], "lunch": None, "minutes": {}}     # nobody has entered the hours yet
MINUTES = 20
DAYS = ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")

Time = Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
Span = Annotated[list[Time], Field(min_length=2, max_length=2)]


class Hours(BaseModel):
    model_config = ConfigDict(extra="forbid")
    days: Annotated[list[Span | None], Field(min_length=7, max_length=7)]      # Sunday first
    lunch: Span | None = None
    minutes: dict[UUID, Annotated[int, Field(ge=5, le=120)]] = {}              # the length of a visit, where it is not 20 minutes

    @model_validator(mode="after")
    def _sane(self):
        for i, day in enumerate(self.days):
            if day and day[0] >= day[1]:
                raise ValueError(f"{DAYS[i]}: the clinic must close after it opens")
        if not any(self.days):
            raise ValueError("the clinic must be open on at least one day")
        if self.lunch and self.lunch[0] >= self.lunch[1]:
            raise ValueError("lunch must end after it begins")
        for n in self.minutes.values():
            if n > max(self._longest(day) for day in self.days if day):
                raise ValueError(f"a visit of {n} minutes fits into no day of these opening hours")
        return self

    def _longest(self, day):
        """Minutes without a break: the morning, the afternoon, or the whole day."""
        mins = lambda t: int(t[:2]) * 60 + int(t[3:])
        a, b = map(mins, day)
        if not self.lunch or mins(self.lunch[1]) <= a or mins(self.lunch[0]) >= b:
            return b - a
        return max(mins(self.lunch[0]) - a, b - mins(self.lunch[1]))


class HoursIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hours: Hours
    was: dict | None      # what stood on the screen when it was opened: another administrator's change is never written over


class ClosureIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    from_day: dt.date
    to_day: dt.date | None = None          # one day only
    provider_id: UUID | None = None        # None: the whole clinic
    label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)] | None = None


class KeepIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    starts_at: AwareDatetime      # the booking that stood on the screen, and the reasons beside it
    provider_id: UUID
    keys: Annotated[list[Annotated[str, StringConstraints(pattern=r"^(weekday|hours [0-9:]{5}-[0-9:]{5}|[0-9a-f-]{36})$")]], Field(min_length=1, max_length=50)]


# ---------- the rules ----------

def load(conn) -> dict:
    """The hours as entered (None: not yet), every closure from today on, and the US holidays to come on which the clinic is not marked as closed."""
    known = {"hours": conn.execute("SELECT hours FROM clinics WHERE clinic_id = current_clinic()").fetchone()["hours"],
             "time_zone": conn.execute("SELECT current_setting('TimeZone') AS z").fetchone()["z"],
             "closures": [{**c, "closure_id": str(c["closure_id"]), "provider_id": c["provider_id"] and str(c["provider_id"])} for c in conn.execute(
                 "SELECT closure_id, provider_id, u.full_name AS provider, from_day, to_day, label FROM closures c LEFT JOIN users u ON u.user_id = c.provider_id "
                 "WHERE removed_at IS NULL AND to_day >= current_date ORDER BY from_day, to_day, closure_id").fetchall()]}
    return {**known, "holidays": offered(known, db.today(conn))}


def minutes(known: dict, provider_id) -> int:
    return ((known["hours"] or USUAL).get("minutes") or {}).get(str(provider_id), MINUTES)


def clock(t: str) -> str:
    h, m = map(int, t.split(":"))
    return f"{h % 12 or 12}:{m:02d} {'AM' if h < 12 else 'PM'}"


def odd(known: dict, at: dt.datetime, provider_id) -> tuple[list[str], str]:
    """What is unusual about this time (the clinic's own clock) with this doctor: a key for every reason why nobody is there, and the words for it. Words
    without a key (lunch, a holiday, hours that nobody has entered) are only said. ([], ""): nothing is unusual."""
    day, t, h, entered = at.date(), at.strftime("%H:%M"), known["hours"] or USUAL, bool(known["hours"])
    shut = [c for c in known["closures"] if c["from_day"] <= day <= c["to_day"]]
    clinic, away = [c for c in shut if not c["provider_id"]], [c for c in shut if c["provider_id"] == str(provider_id)]
    span, over = h["days"][day.isoweekday() % 7], at + dt.timedelta(minutes=minutes(known, provider_id))
    end, key, why = over.strftime("%H:%M") if over.date() == day else "24:00", None, ""
    if not span or t < span[0] or t >= span[1]:
        key = f"hours {span[0]}-{span[1]}" if span else "weekday"
        why = "This is outside Monday to Friday, 9 to 5 (no opening hours are entered yet)." if not entered else \
            f"The clinic is open {clock(span[0])} to {clock(span[1])} that day." if span else f"The clinic is closed on {DAYS[day.isoweekday() % 7]}s."
    elif h.get("lunch") and t < h["lunch"][1] and end > h["lunch"][0]:
        why = f"Lunch is {clock(h['lunch'][0])} to {clock(h['lunch'][1])}."
    elif entered and end > span[1]:
        why = f"The visit would end after the clinic closes at {clock(span[1])}."
    said = []
    if clinic:      # says more than a weekday or the hours, which are then neither said nor remembered as told
        label = next((c["label"] for c in clinic if c["label"]), None)
        said.append(f"The clinic is closed that day{f' ({label})' if label else ''}.")
    if away:
        said.append(f"{away[0]['provider']} is away that day.")
    if not clinic:
        said += [f"This is {x['name']}, and the clinic is not marked as closed." for x in known["holidays"] if x["day"] == day] + [why] * bool(why)
    return [c["closure_id"] for c in clinic + away] + [key] * bool(key and entered and not clinic), " ".join(said)


def away_until(known: dict, today: dt.date, provider_id) -> dt.date | None:
    """The day this doctor is here again, when they are away today or on the next day the clinic is open; None when they are here."""
    span, pid = (known["hours"] or USUAL)["days"], str(provider_id)
    shut = lambda d, who: any(c["provider_id"] == who and c["from_day"] <= d <= c["to_day"] for c in known["closures"])
    ahead = [d for d in (today + dt.timedelta(days=n) for n in range(1, 1100)) if span[d.isoweekday() % 7] and not shut(d, None)]
    return next((d for d in ahead if not shut(d, pid)), None) if shut(today, pid) or ahead and shut(ahead[0], pid) else None


def local(conn, at: dt.datetime) -> dt.datetime:
    """The clinic's own clock (the transaction's time zone, db.scoped)."""
    return conn.execute("SELECT %s::timestamptz::timestamp AS t", (at,)).fetchone()["t"]


def told(conn, at: dt.datetime, provider_id) -> dict:
    """For a booking that is being made: `closed_ok` goes on its row, `unusual` into the answer, so whoever books has always been told."""
    keys, words = odd(load(conn), local(conn, at), provider_id)
    return {"closed_ok": keys, "unusual": words or None}


def unknown(conn) -> tuple[dict, set]:
    """The bookings to come at a time when nobody is there, for a reason that whoever booked them was not told: {appointment_id: (all reasons, the words)},
    and the pairs (appointment_id, new reason)."""
    known, hit, new = load(conn), {}, set()
    for a in conn.execute("SELECT appointment_id, provider_id, closed_ok, starts_at::timestamp AS at FROM appointments "
                          "WHERE status = 'scheduled' AND starts_at > now()").fetchall():
        keys, words = odd(known, a["at"], a["provider_id"])
        if fresh := set(keys) - set(a["closed_ok"]):
            hit[a["appointment_id"]] = keys, words
            new |= {(a["appointment_id"], k) for k in fresh}
    return hit, new


def to_move(conn) -> list[dict]:
    hit, _ = unknown(conn)
    rows = conn.execute(f"SELECT a.*, {RETURN_OF}, p.first_name, p.last_name, p.phone, p.language, p.needs_interpreter, u.full_name AS provider FROM appointments a "
                        "JOIN patients p USING (patient_id, clinic_id) JOIN users u ON u.user_id = a.provider_id WHERE appointment_id = ANY(%s) "
                        "ORDER BY starts_at", (list(hit),)).fetchall() if hit else []
    return [{**r, "why_keys": hit[r["appointment_id"]][0], "why": hit[r["appointment_id"]][1]} for r in rows]


# ---------- US holidays: offered, never switched on ----------

def _nth(year, month, weekday, n):
    """The n-th Monday (0) ... of a month; n = -1: the last one."""
    first = dt.date(year, month, 1)
    d = first + dt.timedelta(days=(weekday - first.weekday()) % 7 + 7 * (max(n, 1) - 1))
    while n == -1 and (d + dt.timedelta(days=7)).month == month:
        d += dt.timedelta(days=7)
    return d


def holidays(year: int) -> list[tuple[dt.date, str]]:
    """The federal holidays and the Friday after Thanksgiving. One on a weekend is also offered on the weekday on which most offices close for it."""
    thanks, out = _nth(year, 11, 3, 4), []
    for d, name in [(dt.date(year, 1, 1), "New Year's Day"), (_nth(year, 1, 0, 3), "Martin Luther King Jr. Day"), (_nth(year, 2, 0, 3), "Presidents' Day"),
                    (_nth(year, 5, 0, -1), "Memorial Day"), (dt.date(year, 6, 19), "Juneteenth"), (dt.date(year, 7, 4), "Independence Day"),
                    (_nth(year, 9, 0, 1), "Labor Day"), (_nth(year, 10, 0, 2), "Columbus Day"), (dt.date(year, 11, 11), "Veterans Day"),
                    (thanks, "Thanksgiving Day"), (thanks + dt.timedelta(days=1), "Day after Thanksgiving"), (dt.date(year, 12, 25), "Christmas Day")]:
        out.append((d, name))
        if d.weekday() > 4:
            out.append((d + dt.timedelta(days=-1 if d.weekday() == 5 else 1), f"{name} (observed)"))
    return out


def offered(known: dict, today: dt.date) -> list[dict]:
    """The holidays on which the clinic is not closed yet, far enough ahead for a return visit in two years (the settings show twelve months)."""
    h = known["hours"] or USUAL
    return [{"day": d, "name": name} for d, name in sorted(x for y in range(4) for x in holidays(today.year + y)) if today <= d <= today + dt.timedelta(days=800)
            and h["days"][d.isoweekday() % 7] and not any(c["provider_id"] is None and c["from_day"] <= d <= c["to_day"] for c in known["closures"])]


# ---------- routes ----------

@app.get("/clinic/hours", dependencies=[Depends(auth.require_role(*FRONT))])
def clinic_hours(conn=conn_for):
    return load(conn)


@app.put("/clinic/hours")
def set_clinic_hours(body: HoursIn, user=Depends(auth.require_role("admin")), conn=conn_for):
    """`booked`: patients who have an appointment at a time that is now outside the hours."""
    old = conn.execute("SELECT clinic_id, hours FROM clinics WHERE clinic_id = current_clinic() FOR NO KEY UPDATE").fetchone()
    if old["hours"] != body.was:
        raise HTTPException(409, "the opening hours were changed meanwhile: open this page again and look at the new ones first")
    new = body.hours.model_dump(mode="json")
    ours = {str(u["user_id"]) for u in conn.execute("SELECT user_id FROM users WHERE role = 'provider'").fetchall()}
    new["minutes"] = {k: v for k, v in new["minutes"].items() if k in ours}      # somebody who is no doctor here any more
    before = unknown(conn)[1]
    conn.execute("UPDATE clinics SET hours = %s WHERE clinic_id = current_clinic()", (Jsonb(new),))
    if new != old["hours"]:
        audit.event(conn, "ADMIN", "clinics", old["clinic_id"], {"hours": [old["hours"], new]})
    return {**load(conn), "booked": len({a for a, _ in unknown(conn)[1] - before})}


@app.post("/clinic/closures", status_code=201)
def add_closures(body: Annotated[list[ClosureIn], Field(min_length=1, max_length=30)], user=Depends(auth.require_role("admin")), conn=conn_for):
    """Days on which the clinic is closed or a doctor away. All or none; of several, those that somebody entered meanwhile are passed over.
    `booked`: patients who have an appointment then and are now to be moved."""
    today, made = db.today(conn), set()
    for c in body:
        to = c.to_day or c.from_day
        if to < c.from_day:
            raise HTTPException(422, "the last day must not be before the first")
        if to < today:
            raise HTTPException(422, "that day is over")
        if (to - c.from_day).days > 366:
            raise HTTPException(422, "at most a year at a time")
        if c.provider_id and not conn.execute("SELECT 1 FROM users WHERE user_id = %s AND role = 'provider'", (c.provider_id,)).fetchone():
            raise HTTPException(422, "provider_id must be a provider of this clinic")
        row = conn.execute("INSERT INTO closures (provider_id, from_day, to_day, label, created_by) VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING closure_id",
                           (c.provider_id, c.from_day, to, None if c.provider_id else c.label, user["sub"])).fetchone()
        if row:
            made.add(str(row["closure_id"]))
    if not made:
        raise HTTPException(409, "these days are entered already")
    return {**load(conn), "booked": len({a for a, k in unknown(conn)[1] if k in made})}


@app.post("/clinic/closures/{closure_id}/remove")
def remove_closure(closure_id: UUID, user=Depends(auth.require_role("admin")), conn=conn_for):
    if not conn.execute("UPDATE closures SET removed_by = %s, removed_at = now() WHERE closure_id = %s AND removed_at IS NULL RETURNING 1", (user["sub"], closure_id)).fetchone():
        raise HTTPException(404, "not on the list any more")
    return load(conn)


@app.get("/appointments/to-move", dependencies=[Depends(auth.require_role(*FRONT))])
def appointments_to_move(conn=conn_for):
    rows = to_move(conn)
    audit.read(conn, "patients", rows, "patient_id")
    return audit.read(conn, "appointments", rows, "appointment_id")


@app.post("/appointments/{appointment_id}/keep", dependencies=[Depends(auth.require_role(*FRONT))])
def keep_appointment(appointment_id: UUID, body: KeepIn, conn=conn_for):
    """The patient comes all the same. Off the list for the reasons that were shown, beside those that whoever booked was told; a new one brings it back."""
    a = conn.execute("SELECT * FROM appointments WHERE appointment_id = %s AND status = 'scheduled' FOR UPDATE", (appointment_id,)).fetchone()
    if not a:
        raise HTTPException(404, "not an open appointment")
    if (a["starts_at"], a["provider_id"]) != (body.starts_at, body.provider_id):      # the patient was asked about another time than the one that stands
        raise HTTPException(409, f"this appointment was moved meanwhile to {local(conn, a['starts_at']):%b %-d, %-I:%M %p}: nothing was changed")
    return conn.execute("UPDATE appointments SET closed_ok = ARRAY(SELECT DISTINCT unnest(closed_ok || %s)) WHERE appointment_id = %s RETURNING *", (body.keys, appointment_id)).fetchone()
