"""One chart per person: finding a patient, the question before a second chart is made, and correcting a wrong name, birthday or sex (migration 040).

Two charts for one person are wrong care: the allergy stands on the one nobody opens. Two charts that already exist are joined in join_charts.py."""
import datetime as dt
import functools
import re
import unicodedata
from typing import Literal
from uuid import UUID

from fastapi import BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, db
from .textcheck import required_text, trim

LIMIT = 50
Name = required_text(1, 100)

# What the front desk needs to tell two people apart, and the patient's own doctor (the last one who saw them, else the last one booked) for the next booking.
ROW = ("p.patient_id, p.clinic_id, p.first_name, p.last_name, p.dob, p.sex, p.phone, p.language, p.needs_interpreter, "
       "ARRAY(SELECT DISTINCT c.first_name || ' ' || c.last_name FROM former_identities c WHERE c.patient_id = p.patient_id "
       "  AND (c.first_name, c.last_name) <> (p.first_name, p.last_name)) AS former_names, "
       "(SELECT user_id FROM users u WHERE u.role = 'provider' AND u.disabled_at IS NULL AND u.user_id = coalesce("
       "  (SELECT provider_id FROM encounters e WHERE e.patient_id = p.patient_id AND e.status <> 'cancelled' ORDER BY date_of_service DESC, created_at DESC LIMIT 1), "
       "  (SELECT provider_id FROM appointments a WHERE a.patient_id = p.patient_id ORDER BY starts_at DESC LIMIT 1))) AS provider_id ")


# ---------- names ----------

NICKNAMES = [set(g.split()) for g in """
abigail abby|albert al bert|alexander alex sandy|alexandra alex sandra|andrew andy drew|anthony tony|barbara barb babs|benjamin ben benny|catherine katherine kathryn cathy kathy kate katie kay
muhammad mohammad mohammed mohamed md|alejandro alex|charles charlie chuck|christina christine chris tina|christopher chris|cynthia cindy|daniel dan danny|david dave|deborah debra deb debbie|donald don donnie|dorothy dot dottie|edward ed eddie ted
eleanor ellie nell|elizabeth liz beth betty betsy eliza lisa libby|eugene gene|frances fran|francis frank|francisco paco pancho fco|frederick fred|george geo|gerald jerry|gregory greg|guadalupe lupe lupita gpe
guillermo memo|harold hal harry|henry hank harry|ignacio nacho|james jim jimmy jamie jas|janet jan|jeffrey jeff|jennifer jen jenny|jessica jess|jesus chuy|john jack johnny jon|jonathan jon|jose pepe|sean shawn shaun
joseph joe joey|joshua josh|judith judy|kenneth ken kenny|lawrence larry|leonard leo len lenny|margaret maggie meg peggy marge|maria ma|mary molly polly|matthew matt|michael mike mick|nancy nan
nicholas nick|pamela pam|patricia pat patty tricia trish|patrick pat|peter pete|philip phillip phil|raymond ray|rebecca becky|richard rich rick dick|robert bob rob bobby robbie bert|roberto beto
ronald ron ronnie|saint st|samuel sam|sandra sandy|stephen steven steve|susan sue suzanne|theodore ted|theresa teresa terry terri|thomas tom tommy|timothy tim|victoria vicky|vincent vince|walter walt
william wm bill will billy willie liam|antonio tony|arthur art|beverly bev|bradley brad|clifford cliff|douglas doug|eduardo lalo|enrique kike|gabriel gabriella gabrielle gabe|gertrude trudy|isabel isabella bella
jacob jake|jacqueline jackie|manuel manny|marjorie margie|martha marty|mildred millie|nathan nathaniel nate|rosemary rosie|russell russ|sarah sally sadie|stephanie steph|veronica ronnie|virginia ginny|zachary zack zach""".replace("\n", "|").split("|") if g]

TITLES = set("mr mrs ms miss dr".split())
SUFFIXES = set("jr sr ii iii iv".split())
UNNAMED = set("baby boy girl twin triplet newborn infant bb bg".split())       # a newborn before it has a name: Twin A is not Twin B
LABELS = set("dob born birthday tel phone cell".split())
_ALIKE = str.maketrans("øłđı", "oldi", " \t'’‘`´ʻʼ.,-‐‑–")
_BETWEEN = re.compile(r"[\s,;:/()\[\]{}\"“”.&*#+|<>=!‐‑–-]+")


def plain(t: str) -> str:
    """The same as plain_name() in the database (a test compares them)."""
    return re.sub("[\u0300-\u036f]", "", unicodedata.normalize("NFKD", t).lower()).replace("ß", "ss").replace("æ", "ae").replace("œ", "oe").replace("ς", "σ").translate(_ALIKE)


def _split(text: str) -> list[str]:
    return [w for w in map(plain, _BETWEEN.split(text)) if re.search(r"\w", w)]


# ---------- search ----------

ISO = re.compile(r"(?<!\w)(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?!\w)")
US = re.compile(r"(?<!\w)(\d{1,2})\s*[-/.]\s*(\d{1,2})\s*[-/.]\s*(\d{4}|\d{2})(?!\w)")
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_MONTH = "(jan|feb|mar|apr|may|june?|july?|aug|sept?|oct|nov|dec|january|february|march|april|august|september|october|november|december)"
MONTH_FIRST = re.compile(rf"\b{_MONTH}\.? (\d{{1,2}})(?:st|nd|rd|th)?,? (\d{{4}})\b", re.I)
DAY_FIRST = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)? {_MONTH}\.?,? (\d{{4}})\b", re.I)
EIGHT = re.compile(r"(?<!\w)(\d{1,2})( ?)(\d{1,2})\2(\d{4})(?!\w)")          # 01221960, 1 22 1960: a birthday typed without strokes, or a phone number being typed
EXTENSION = re.compile(r"(?<=\d)\s*,?\s*(?:ext\.?|x)\s*\d+", re.I)
NUMBER = re.compile(r"(?<!\w)\+?[\d(][\d\s().+-]*(?!\w)")


def _dates(y, m, d, today) -> list[dt.date]:
    """The birthdays that can be meant: 60 is 1960, 22 is 1922 or 2022, and a first number over 12 is the day."""
    years = [int(y)] if len(y) == 4 else [1900 + int(y), 2000 + int(y)]
    m = m if m.isdecimal() else MONTHS.index(m[:3].lower()) + 1
    m, d = (int(d), int(m)) if int(m) > 12 else (int(m), int(d))
    out = []
    for year in years:
        try:
            out.append(dt.date(year, m, d))
        except ValueError:
            pass
    return [x for x in out if x <= today]


def read_query(q: str, today: dt.date) -> dict:
    """{"words", "dates": one list of possible days per date typed, "numbers": digits of a phone number, "eight": (digits, days) = either}: everything typed has to fit.
    "hints" (Mrs., Jr., a single digit) only decide who stands first: the chart may not hold them. "whole": all of it as one word."""
    dates, numbers, eight, hints = [], [], [], []
    q = "".join(c for c in unicodedata.normalize("NFKC", q) if unicodedata.category(c) != "Cf")       # full-width digits, invisible characters out of a copied e-mail
    for rx, order in ((ISO, (1, 2, 3)), (US, (3, 1, 2)), (MONTH_FIRST, (3, 1, 2)), (DAY_FIRST, (3, 2, 1))):
        q = rx.sub(lambda m: dates.append(_dates(*(m[i] for i in order), today)) or " ", q)

    def both(m):
        if not m[2] and len(m[0]) != 8:
            return m[0]
        eight.append((m[1] + m[3] + m[4], _dates(m[4], m[1], m[3], today)))
        return " "

    def number(m):
        digits = re.sub(r"\D", "", m[0])
        digits = digits[1:] if len(digits) == 11 and digits[0] == "1" else digits
        (hints if len(digits) < 3 else numbers).append(digits)
        return " "
    q = NUMBER.sub(number, EIGHT.sub(both, EXTENSION.sub(" ", q)))
    words = _split(q)
    sure = [w for w in words if w not in TITLES | SUFFIXES | LABELS] or ([] if dates or numbers or eight else words)
    return {"words": sure, "dates": dates, "numbers": numbers, "eight": eight, "hints": [*hints, *(w for w in words if w not in sure)], "whole": plain(q).replace(" ", "")}


DIGITS = "regexp_replace(coalesce(p.phone, ''), '\\D', '', 'g')"


def search(conn, q: str) -> list[dict]:
    """Any part of a name in any order (a former name too), a birthday, a phone number, or several of them together. Names that START with what was typed first.
    Nobody found: once more without a middle initial, with the long or short form of each name (Bob = Robert) and with both names written as one word.
    `loose`: something typed is not on that chart (Baby Boy 1, Jr., a middle initial), so a person has to look before it is opened."""
    want = read_query(q[:200], db.today(conn))
    if q.strip() and not any(want[k] for k in ("words", "dates", "numbers", "eight")):      # "1", "12": a number still being typed fits everybody
        return []
    words = want["words"][:8]
    rows = _search(conn, want, words, LIMIT if q.strip() else 100)
    shorter = [w for w in words if len(w) > 1 or not w.isascii()]
    rows = rows or (_search(conn, want, shorter, LIMIT, wide=True) if shorter else [])
    return [r if _fits(r, want, words) else {**r, "loose": True} for r in rows]


def _fits(r: dict, want: dict, typed: list[str]) -> bool:
    """Every word that was typed begins a word of this name (or of a former one), each its own: "Ann Smith" is not Joanna Smithson, the J in Robert J Tabbert not the Jr."""
    if any(len(n) == 10 and n not in re.sub(r"\D", "", r["phone"] or "") for n in want["numbers"]):
        return False
    says = {h for h in want["hints"] if h not in TITLES | LABELS}
    for first, last in [(r["first_name"], r["last_name"]), *((n, "") for n in r["former_names"] or [])]:
        first, last = _split(first), _split(last)
        on, one = [w for w in (*first, *last)], ["".join(first + last), "".join(last + first), "".join(last)]
        if says - {*on, *one, "".join(first)}:
            continue
        if any(x.startswith("".join(typed)) for x in one):       # O Brien = O'Brien, Jo Ann = JoAnn, 王小明
            return True
        left = [w for w in on if w not in SUFFIXES]
        for w in sorted(typed, key=len, reverse=True):
            hit = next((x for x in left if x.startswith(w)), None)
            if hit is None:
                break
            left.remove(hit)
        else:
            return True
    return False


def _search(conn, want, words, limit, wide=False):
    where, args = ["p.clinic_id = current_clinic()"], {}
    like = lambda w: re.sub(r"([\\%_])", r"\\\1", w)      # noqa: E731
    for n, w in enumerate(words):
        args[f"b{n}"] = [like(w) + "%", "% " + like(w) + "%"]
        args[f"w{n}"] = [f"%{like(w)}%", *(x + g + "%" for group in NICKNAMES if wide and w in group for g in group for x in ("", "% "))]      # "al" for Albert begins a name, it is not a part of every Alvarez
        where.append(f"(p.name_key LIKE ANY(%(w{n})s) OR p.patient_id IN (SELECT c.patient_id FROM former_identities c WHERE plain_name(c.first_name) || ' ' || plain_name(c.last_name) LIKE ANY(%(w{n})s))"
                     + (f" OR replace(p.name_key, ' ', '') LIKE (%(w{n})s::text[])[1] OR split_part(p.name_key, ' ', 2) || split_part(p.name_key, ' ', 1) LIKE (%(w{n})s::text[])[1])" if wide else ")"))      # 王小明
    for n, days in enumerate(want["dates"]):
        args[f"d{n}"] = days
        where.append(f"p.dob = ANY(%(d{n})s::date[])")
    for n, digits in enumerate(want["numbers"]):
        args[f"n{n}"] = digits
        where.append(f"({DIGITS} LIKE '%%' || %(n{n})s || '%%'" + (f" OR length({DIGITS}) = 7 AND {DIGITS} = right(%(n{n})s, 7))" if len(digits) == 10 else ")"))      # filed without the area code
    for n, (digits, days) in enumerate(want["eight"]):
        args |= {f"e{n}": digits, f"f{n}": days}
        where.append(f"({DIGITS} LIKE '%%' || %(e{n})s || '%%' OR p.dob = ANY(%(f{n})s::date[]))")
    order = [f"p.name_key LIKE ANY(%(b{n})s)" for n in range(len(words))]
    order = [f"({' AND '.join(order)}) DESC"] if order else []
    if want["whole"]:       # "J.R.", "Max Born", "Sr. Teresa": exactly what was typed comes before everything that was read into it
        args |= {"all": like(want["whole"]) + "%", "all2": "% " + like(want["whole"]) + "%"}
        order.insert(0, "(replace(p.name_key, ' ', '') LIKE %(all)s OR p.name_key LIKE %(all2)s) DESC")
    for n, w in enumerate(want["hints"][:4]):
        args[f"h{n}"] = "%" + like(w) + "%"
        order.append(f"p.name_key LIKE %(h{n})s DESC")
    return conn.execute(f"SELECT {ROW} FROM patients p WHERE {' AND '.join(where)} ORDER BY {', '.join([*order, 'lower(p.last_name), lower(p.first_name), p.dob'])} LIMIT {limit}", args).fetchall()


NONE: frozenset = frozenset()
GROUPS_OF = {w: frozenset(i for i, g in enumerate(NICKNAMES) if w in g) for w in set().union(*NICKNAMES)}


# ---------- the same person? ----------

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
    """Two first names, or two last names, as they were typed: 2 the same (without title, or with a middle initial only one of them has), 1 can be the same (a typing slip,
    a short form, some of the words of a longer name, Jr. or not, another initial), 0 another name."""
    (a, jr), (b, jr2) = _words(a), _words(b)
    if not a or not b:       # "-" or "." where nobody knew the name
        return 0
    long_a, long_b = ([w for w in n if len(w) > 1 or not w.isascii()] or n for n in (a, b))
    i, i2 = (set(n) - set(m) for n, m in ((a, long_a), (b, long_b)))       # initials
    x, y = "".join(long_a), "".join(long_b)
    if "".join(a) == "".join(b) or x == y:       # O Brien = O'Brien, Grace M = Grace
        return 2 if jr == jr2 and (not i or not i2 or i == i2) else 1
    short, long = sorted((x, y), key=len)
    if len(short) == 1:
        return int(long.startswith(short))
    if set(long_a) <= set(long_b) or set(long_b) <= set(long_a):       # Van An = An, de la Cruz = Cruz, in any order
        return 1
    if len(short) >= 3 and (long.startswith(short) or long.endswith(short)):
        return 1
    if (len(long_a) == len(long_b) or min(len(long_a), len(long_b)) == 1) and all(map(_word, long_a, long_b)):       # Mary Beth = Mary Elizabeth, Peggy Ann = Margaret; not Mary Ann = Mary Beth
        return 1
    return int(_slip(x, y))


def _slip(x: str, y: str) -> bool:
    short = min(len(x), len(y))
    most = 0 if short < 3 else 1 if short < 7 else 2
    if len(set(x) ^ set(y)) > 2 * most:       # one slip changes at most two letters; most names end here, without the slow count
        return False
    return typos(x, y, most) <= most


def _word(x: str, y: str) -> bool:
    return not GROUPS_OF.get(x, NONE).isdisjoint(GROUPS_OF.get(y, NONE)) or _slip(x, y) or min(len(x), len(y)) > 1 and (x.startswith(y) or y.startswith(x))       # Jo = Josephine


@functools.lru_cache(100_000)
def _words(name: str) -> tuple[list[str], set[str]]:
    """The words of a name, and its Jr. / Sr."""
    words = _split(name)
    keep = [w for w in words if w not in TITLES | SUFFIXES] or words
    return keep, {w for w in words if w in SUFFIXES and w not in keep}


@functools.lru_cache(10_000)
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


def same_phone(a, b) -> bool:
    a, b = ten(a), ten(b)
    return bool(a and b) and a[-min(len(a), len(b)):] == b[-min(len(a), len(b)):]       # written down without the area code


def alike(a: dict, b: dict) -> tuple[int, str]:
    """How much speaks for these two being one person, and why, in words for the front desk; (0, "") = no reason to ask. a, b: first_name, last_name, dob, phone.
    One thing in common is ordinary (a family shares a name and a phone, in a clinic of thousands someone shares the birthday), so two are needed. A name one letter
    off with a birthday far off is not asked about: in a clinic of 10,000 that was every 50th new patient, and Mary Williams is not Mark Williams."""
    first, last = _name(a["first_name"], b["first_name"]), _name(a["last_name"], b["last_name"])
    swapped = min(_name(a["first_name"], b["last_name"]), _name(a["last_name"], b["first_name"]))
    if swapped > min(first, last):
        first = last = swapped
    day = 2 if a["dob"] == b["dob"] else 1 if b["dob"] in slips(a["dob"]) else 0
    phone = same_phone(a["phone"], b["phone"])
    if not ((day == 2 and (first or last or phone)) or (day == 1 and ((first and last) or phone)) or (phone and first) or (first == last == 2)):
        return 0, ""
    says = ["same name" if first == last == 2 else "nearly the same name" if first and last else "same first name" if first == 2 else "same last name" if last == 2 else "",
            "same birthday" if day == 2 else "birthday almost the same" if day else "", "same phone" if phone else ""]
    return first + last + day + 2 * phone, ", ".join(s for s in says if s)


def _names(a: dict, b: dict) -> tuple[int, int]:
    """First and last names compared (_name), also when they were typed the wrong way round."""
    straight = _name(a["last_name"], b["last_name"]), _name(a["first_name"], b["first_name"])
    return straight if min(straight) == 2 else max(straight, (_name(a["first_name"], b["last_name"]), _name(a["last_name"], b["first_name"])), key=min)


def same_names(a: dict, b: dict) -> bool:
    return _names(a, b) == (2, 2)


def one_person(a: dict, b: dict) -> bool:
    """Two charts that exist: do they look like one person's? Stricter than alike(): the birthday, at most one slip away, and both names; a slip needs the same names or the same phone, another last name
    (married) the same phone and first name. Boy and girl twins (Paul and Paula) are two people, and so are Twin A and Twin B."""
    same = a["dob"] == b["dob"]
    if not same and b["dob"] not in slips(a["dob"]):
        return False
    names, phone = _names(a, b), same_phone(a["phone"], b["phone"])
    if min(names) < 2 and ({a["sex"], b["sex"]} == {"M", "F"} or UNNAMED & {*_words(a["first_name"])[0], *_words(b["first_name"])[0]}):
        return False
    return min(names) == 2 or bool(min(names) and (same or phone)) or phone and _name(a["first_name"], b["first_name"]) >= (1 if same else 2)


def doubles(faces: list[dict]) -> list[tuple]:
    """The pairs of charts among these that look like one person's, in the order they come. Compared are only charts that share a birthday, both names or a phone: every two would take minutes."""
    groups, found = {}, {}
    for f in faces:
        first, last = ({"".join(w), "".join(x for x in w if len(x) > 1)} - {""} for w in (_words(f["first_name"])[0], _words(f["last_name"])[0]))
        for key in {f["dob"], *(tuple(sorted((x, y))) for x in first for y in last), ten(f["phone"])[-7:]} - {""}:
            groups.setdefault(key, []).append(f)
    for key, group in groups.items():
        if isinstance(key, str) and len(group) > 50:       # the number of a nursing home, or 555-0100
            continue
        for n, a in enumerate(group):
            for b in group[n + 1:]:
                if a["patient_id"] != b["patient_id"] and (a["patient_id"], b["patient_id"]) not in found and one_person(a, b):
                    found[(a["patient_id"], b["patient_id"])] = found[(b["patient_id"], a["patient_id"])] = min(a["n"], b["n"])
    return sorted({tuple(sorted(p)): n for p, n in found.items()}, key=lambda p: (found[p], p))


def near(conn, who: dict, besides: dict | None = None) -> list[dict]:
    """The charts that can already be this person, likeliest first; what a chart said before a correction, or a chart that was joined into it, counts too. besides = the chart being corrected: only
    charts that come closer to it are named, the others were a question when it was made."""
    names = {x for n in (who["first_name"], who["last_name"]) for x in (plain(n), "".join(_words(n)[0]))} - {""}
    args = {"besides": besides and besides["patient_id"], "days": [who["dob"], *slips(who["dob"])], "phone": ten(who.get("phone")), "names": list(names)}
    fits = f"(%(phone)s <> '' AND {DIGITS} LIKE '%%' || %(phone)s || '%%')"
    rows = conn.execute(
        f"SELECT p.patient_id, p.first_name, p.last_name, p.dob, p.phone, false AS before FROM patients p WHERE p.clinic_id = current_clinic() AND p.patient_id IS DISTINCT FROM %(besides)s "
        f"AND (p.dob = ANY(%(days)s) OR {fits} OR split_part(p.name_key, ' ', 1) = ANY(%(names)s) OR split_part(p.name_key, ' ', 2) = ANY(%(names)s)) UNION ALL "
        f"SELECT p.patient_id, c.first_name, c.last_name, c.dob, p.phone, true FROM former_identities c JOIN patients p USING (patient_id, clinic_id) WHERE p.clinic_id = current_clinic() "
        f"AND p.patient_id IS DISTINCT FROM %(besides)s AND (c.dob = ANY(%(days)s) OR {fits} OR plain_name(c.first_name) = ANY(%(names)s) OR plain_name(c.last_name) = ANY(%(names)s))",
        args).fetchall()
    best = {}
    for r in rows:
        points, why = alike(who, r)
        if points > best.get(r["patient_id"], (0,))[0] and not (besides and alike(besides, r)[0] >= points):
            best[r["patient_id"]] = points, f"{why} (before a correction)" if r["before"] else why
    first = sorted(best, key=lambda i: -best[i][0])[:10]
    found = conn.execute(f"SELECT {ROW} FROM patients p WHERE p.patient_id = ANY(%s)", (first,)).fetchall() if first else []
    found = [{**r, "why": best[r["patient_id"]][1]} for r in sorted(found, key=lambda r: (-best[r["patient_id"]][0], r["last_name"], r["first_name"]))]
    return audit.read(conn, "patients", found, "patient_id")


def questions(conn, who: dict, yes: bool, seen: list[UUID] | None, besides: dict | None = None) -> list[dict]:
    """The charts still to be asked about. A yes counts for the charts the screen showed (`seen`), not for one that was made meanwhile, or by the first of two clicks."""
    if yes and seen is None:
        return []
    same = near(conn, who, besides)
    return same if not yes or {r["patient_id"] for r in same} - set(seen) else []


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
from . import hours  # noqa: E402

FIELDS = ("first_name", "last_name", "dob", "sex")


class Identity(BaseModel):
    model_config = ConfigDict(extra="forbid")
    first_name: Name
    last_name: Name
    dob: dt.date
    sex: Literal["M", "F", "U"]


class Shown(BaseModel):
    """As it stands on file, however odd: a name of one space is what a correction is for."""
    model_config = ConfigDict(extra="forbid")
    first_name: str = Field(max_length=500)
    last_name: str = Field(max_length=500)
    dob: dt.date
    sex: Literal["M", "F", "U"]


class Correction(Identity):
    was: Shown                        # what the screen showed: a correction someone else made meanwhile is never undone in silence
    reason: required_text(3, 300)
    confirm: bool = False             # the questions of the 409 were answered with yes
    seen: list[UUID] | None = Field(None, max_length=50)      # ... and these charts were on it


@app.post("/patients/{patient_id}/correct", dependencies=[Depends(auth.require_role(*FRONT))])
def correct(patient_id: UUID, body: Correction, background: BackgroundTasks, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """The old values stay on file (patient_corrections). Signed notes, letters that have gone and claims that were sent are not touched; what is written or sent
    from now on carries the new ones. 409 with `different_person` (next to nothing is left of who this chart was) and / or `possible_duplicates` unless confirmed."""
    from . import papers                     # papers.py is read after this module
    one_at_a_time(conn)
    p = conn.execute("SELECT * FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (patient_id,)).fetchone()
    if not p:
        raise HTTPException(404, "patient not found")
    audit.read(conn, "patients", [p], "patient_id")
    new, was = body.model_dump(include=set(FIELDS)), body.was
    if (trim(p["first_name"]), trim(p["last_name"]), p["dob"], p["sex"] or "U") != (trim(was.first_name), trim(was.last_name), was.dob, was.sex):
        raise HTTPException(409, "Someone else has changed this patient's details meanwhile. Nothing was saved: look at them again.")
    who = lambda x: [x[k] for k in FIELDS[:3]]      # noqa: E731
    if new == {**{k: p[k] for k in FIELDS}, "sex": p["sex"] or "U"}:
        raise HTTPException(422, "nothing is different from what is on file")
    if who(new) != who(p):
        if body.dob != p["dob"]:
            born(conn, body.dob)
        other = not alike({**new, "phone": None}, {**p, "phone": None})[0]
        same = questions(conn, {**new, "phone": p["phone"]}, body.confirm, body.seen, besides=p)
        if same or other and not body.confirm:
            raise HTTPException(409, {"message": "Look again before this is saved.", "different_person": other, "possible_duplicates": as_json(same)})
    conn.execute("SELECT set_config('app.correction_reason', %s, true)", (body.reason,))
    p = conn.execute("UPDATE patients SET first_name = %(first_name)s, last_name = %(last_name)s, dob = %(dob)s, sex = %(sex)s WHERE patient_id = %(id)s RETURNING *",
                     {**new, "id": patient_id}).fetchone()
    background.add_task(papers.look, user["clinic"], user["sub"], patient_id)      # an insurer's sheet or a note for work that has gone may carry the old name or birthday
    # today's insurance check asked the payer about the old name and birthday: ask again, so nobody has to think of it
    insurance = None
    if p["insurance_payer_id"] and conn.execute("SELECT 1 FROM eligibility_checks WHERE patient_id = %s AND checked_at::date = current_date LIMIT 1", (patient_id,)).fetchone():
        try:
            with conn.transaction():      # shortcut: the payer is asked while the lock on new charts is held; ask after the commit once a real, slow payer is connected
                insurance = "active" if check_eligibility(conn, patient_id)["active"] else "not active"
        except HTTPException:
            insurance = "could not be checked"
    return {**shown(p), "insurance": insurance}


def shown(p: dict) -> dict:
    for k in ("name_key", "joined_into"):      # only for comparing, and always empty on a chart that can be opened
        p.pop(k, None)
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
        "AND a.starts_at > %(starts_at)s::timestamptz - make_interval(mins => %(minutes)s) AND a.starts_at < %(starts_at)s::timestamptz + make_interval(mins => %(minutes)s) ORDER BY a.starts_at",
        {**appointment, "minutes": hours.minutes(hours.load(conn), appointment["provider_id"])}).fetchall(), "patient_id")
