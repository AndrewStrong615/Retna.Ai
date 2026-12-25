"""The visit assistant listens along: what was said a moment ago, against what is on file about THIS patient. While the patient is still in the chair.

It is asked after every finished sentence (POST /encounters/{id}/listen) and answers with facts, mostly none. Each fact holds what was said and what is on
file, with its day. The rules:
- It never says which of the two is wrong, never advises, writes nothing and holds nothing up. The checks before signing stay as they are.
- It never calls a paid model: the dictation is read by the offline reader (scribe.offline), and nothing of that reading is kept.
- A wrong alarm costs more here than a missed one: the physician is at the slit lamp. So whoever speaks of another clinic, of somebody else or of something
  uncertain is left alone, and only clear differences count.
Where the facts come from: each_eye.today (right and left mixed up), drug_check.visit (a label rules a drug out), and here: allergies denied, the last
pressure, the last injection, "never treated", and a drug that was stopped before because of a problem.
"""
import datetime as dt
import hashlib
import logging
import re
from dataclasses import dataclass, field
from uuid import UUID

from fastapi import Depends
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, cds, deid, drug_check, each_eye, join_charts, logsafe, own_words, scribe
from . import scribe_review as sr
from .treatments import DRUGS
from .main import _latest_draft, _own_open_encounter, _plan_words, app, chart_lists, conn_for, scribe_input

log = logging.getLogger("aetheris.listen")
I = re.I
EYES = {"OD": "Right eye", "OS": "Left eye"}


@dataclass(frozen=True)
class Chart:
    """What is on file from before this visit. pressures: eye -> (value, day), the newest; given: {"code", "name", "eye", "on", "drug"}; stopped: medication rows."""
    day: dt.date
    allergies: list = field(default_factory=list)
    pressures: dict = field(default_factory=dict)
    given: list = field(default_factory=list)
    stopped: list = field(default_factory=list)


def _q(words) -> str:
    w = " ".join(str(words).split()).strip(" ,;.")
    return f'"{w[:109] + "…" if len(w) > 110 else w}"'


def _fact(about: str, said: str, file: str, on=None) -> dict:
    """about: the eye and the thing; said: today's words; file: what the chart says; on: its day. The id leaves today's words out: a line that was put away stays away while the sentence grows."""
    return {"id": hashlib.sha256("\x1f".join((about, file, str(on))).encode()).hexdigest()[:16], "about": about, "said": said, "file": file, "on": str(on) if on else None}


# ---------- what was said about the past ----------

# somebody else's measurement, or one nobody is sure of: it may well differ from ours
ELSEWHERE = re.compile(r"\b(?:outside|elsewhere|another|other|referr\w+|dr\.?|doctor|clinic|hospital|urgent care|emergency|records?|optometrist|at home|home|per (?:patient|her|his|the)|reports?|reported|says?|said|states?|claims?|thinks?|believes?|"
                       r"unsure|not sure|maybe|perhaps|possibly|about to|mother|father|brother|sister|family|wife|husband|son|daughter)\b", I)
_NO_ALLERGY = re.compile(r"\b(?:nkd?a\b|(?:no|denies(?: any)?|without) (?:known )?(?:(?:drug|medication|medicine|food)(?:(?: or| and|,) (?:drug|medication|medicine|food))? )?allerg(?:y|ies)\b|not allergic to any\w*)", I)
_BUT = re.compile(r"\b(?:except|besides|apart|aside|other|but|only|just|new|changes?|yet|asked|ask|card|question)\b", I)
_LAST_IOP = re.compile(r"\b(?:last|previous|prior)(?: visit'?s?| time'?s?)? (?:intra-?ocular )?(?:pressures?|iops?|tensions?)\b(?P<rest>.*)|\b(?:pressures?|iops?|tensions?) (?:was|were)\b(?P<mid>.*?)\b(?:at (?:the |her |his |their )?|on (?:the )?)?(?:last|previous|prior) (?:visit|time|exam)\b", I)
_TODAY = re.compile(r"\b(?:today|now|currently|this (?:morning|visit)|so|versus|vs|compared|goal|target|before that|and before|up to|down to|from|to)\b", I)
_HIGH = re.compile(r"\b(?:highest|max\w*|peak|goal|target|before)\b", I)
_LAST_SHOT = re.compile(rf"\b(?:last|previous|most recent) (?P<shot>(?:intra-?vitreal )?(?:injections?|shots?)|{'|'.join(rx.pattern for rx, _ in DRUGS)})\b", I)
_NUMBER = {w: i for i, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), 1)} | {"a": 1, "couple": 2}
_HOW_LONG = re.compile(rf"\b(\d{{1,3}}|{'|'.join(_NUMBER)}) (day|week|month|year)s?\b", I)
_NEVER = re.compile(r"\b(?:never (?:had|been given|received|gotten) (?:an? |any )?|no (?:prior|previous|past|earlier|history of|hx of) |denies (?:any )?(?:prior|previous|past|history of) )(?:(?:intra-?vitreal|eye|ocular|intra-?ocular|retinal|cataract|glaucoma) )?"
                    r"(?P<what>injections?|shots?|lasers?|laser treatments?|surger(?:y|ies)|operations?)\b(?! (?:complication|reaction|problem|trauma|issue|site|pain))|(?P<naive>\btreatment[- ]na[iï]ve\b)", I)
_WANT = {"i": lambda g: g["code"] == "67028" or not g["code"] and re.search(r"inject|intra-?vitreal", g["name"], I),
         "l": lambda g: bool(re.search(r"laser|yag|iridotomy|trabeculoplasty|photocoag|prp|slt|capsulotomy", g["name"], I)),
         "s": lambda g: bool(re.search(r"surgery|extraction|phaco|vitrectomy|trabeculectomy|shunt|graft|kerato(?:plasty)|buckle|implant of|removal of cataract|cataract", g["name"], I)) and not re.search(r"laser|capsulotomy", g["name"], I)}
# why a drug was stopped that matters when it is wanted again; a finished course does not
_PROBLEM = re.compile(r"\b(?:allerg\w*|burn\w*|sting\w*|redness|red eyes?|irritat\w*|itch\w*|rash|swell\w*|swollen|hives|pain\w*|headaches?|dizz\w*|faint\w*|fatigue|tired\w*|asthma|wheez\w*|breath\w*|cough|slow (?:pulse|heart\w*)|bradycardia|"
                      r"not (?:tolerat\w+|work\w*|help\w*|effective|low\w+)|(?:did|does|do)(?:n't| not) (?:tolerate|work|help|lower|respond)|intoleran\w*|could(?:n't| not) tolerate|poorly tolerated|ineffective|no (?:effect|response)|non-?respon\w+|fail\w*|"
                      r"side effects?|reactions?|steroid respon\w+|pressure (?:rise|spike|went up|rose|increase)|(?:raised|high|higher) (?:iop|pressure)|cost\w*|expensive|afford\w*|not covered|dark\w* (?:iris|skin|lids?))\b", I)


def _eyes(words: str) -> set[str]:
    found = sr.sides(words)
    return {"OD", "OS"} if "OU" in found else {e for e in found if e in EYES}


def _in(words: str) -> str:
    return {"OD": ", right eye", "OS": ", left eye", "OU": ", both eyes"}.get(words, "")


def _sentences(text: str):
    for a, b in sr.sentences(text):
        if b - a < 600:             # longer is no sentence: speech without a full stop, where nobody can tell what belongs to what
            yield text[a:b].strip(), text[b:b + 160]


def _taken_back(after: str) -> bool:
    return bool(sr.CORRECTION.match(after.lstrip(" .,;")) or re.match(r"[\s.,;]*(?:sorry|wait|oops|scratch|strike|correction|actually|no,)", after, I))


def allergies(text: str, chart: Chart) -> list[dict]:
    if not chart.allergies:
        return []
    for s, after in _sentences(text):
        for m in _NO_ALLERGY.finditer(s):
            rest = s[m.end():]
            about = re.match(r"\s+to\s+(.+)", rest, I)
            if _BUT.search(s) or ELSEWHERE.search(re.sub(r"\b(?:patient )?(?:reports?|says?|states?)\b", " ", s, flags=I)) or _taken_back(after) or re.search(r"\?\s*$", s):
                continue
            listed = chart.allergies
            if about and not re.match(r"(?:any\w*|(?:any )?(?:drugs?|medications?|medicines?|meds|foods?))\b", about[1], I):
                said = cds.read(re.split(r"[,.;]", about[1])[0]).ingredients
                listed = [a for a in listed if said & cds.read(a["substance"]).ingredients or a["substance"].lower() in about[1].lower()]
            if listed:
                return [_fact("Allergies", _q(m.group(0)), ", ".join(a["substance"] + (f" ({a['reaction']})" if a.get("reaction") else "") for a in listed[:4]) + (f" and {len(listed) - 4} more" if len(listed) > 4 else ""))]
    return []


def last_pressure(text: str, chart: Chart) -> list[dict]:
    """"Last pressure was 18 in the right eye": 3 or more away from what was measured here. The newest of the chart only: "highest", "target" are other numbers."""
    out = []
    for s, after in _sentences(text):
        m = _LAST_IOP.search(s)
        if not m or not chart.pressures or ELSEWHERE.search(s) or _HIGH.search(s) or _taken_back(after) or sr.CORRECTION.search(s):
            continue
        words = _TODAY.split(m["rest"] if m["rest"] is not None else m["mid"])[0]
        nums = [n for n in re.finditer(r"(?<![\d/.])\d{1,2}(?![\d/]|\.\d)(?!\s*(?:%|weeks?|months?|days?|years?|times?|plus|\+))", words)]
        if not nums or any(int(n.group()) < 3 for n in nums):
            continue
        got, free = sr._pressures(words, nums)
        side = _eyes(s)
        if free and len(side) == 1 and not any(got.values()):
            got[next(iter(side))], free = free, []
        for e in EYES:
            if len(got[e]) == 1 and e in chart.pressures and abs(got[e][0] - chart.pressures[e][0]) >= 3:
                out.append(_fact(f"{EYES[e]}, last pressure", _q(s), f"{chart.pressures[e][0]:g}", chart.pressures[e][1]))
        if len(free) == 1 and not side and not any(got.values()) and all(abs(free[0] - v) >= 3 for v, _ in chart.pressures.values()):
            out.append(_fact("Last pressure", _q(s), ", ".join(f"{EYES[e].lower()} {v:g}" for e, (v, _) in sorted(chart.pressures.items())), max(d for _, d in chart.pressures.values())))
    return out


def _days(m: re.Match) -> tuple[int, int]:
    """(days, how many days off is still the same)"""
    n = int(m[1]) if m[1].isdigit() else _NUMBER[m[1].lower()]
    unit = {"day": 1, "week": 7, "month": 30, "year": 365}[m[2].lower()]
    return n * unit, max(10 if unit > 1 else 3, round(n * unit * .3), unit // 2)


def last_injection(text: str, chart: Chart) -> list[dict]:
    shots = [g for g in chart.given if _WANT["i"](g) and g["eye"] in ("OD", "OS", "OU")]
    if not shots:
        return []
    out = []
    for s, after in _sentences(text):
        m = _LAST_SHOT.search(s)
        if not m or ELSEWHERE.search(s) or _taken_back(after) or sr.CORRECTION.search(s) or sr.PLANNED.search(s[:m.start()]) or re.search(r"\b(?:his|her|the)? ?(?:first|second|third|\d(?:st|nd|rd|th))\b", s, I):
            continue
        side = _eyes(s) or set(EYES)
        mine = {e: max((g for g in shots if g["eye"] in (e, "OU")), key=lambda g: g["on"], default=None) for e in side}
        mine = {e: g for e, g in mine.items() if g}
        if not mine:
            continue
        newest = sorted({(g["on"], e, g["drug"] or "") for e, g in mine.items()}, reverse=True)
        file = ", ".join(f"{EYES[e].lower()} {on:%b %-d, %Y}{' ' + d if d else ''}" for on, e, d in newest)
        when = _HOW_LONG.search(s, m.end()) if re.search(r"\bago\b", s[m.end():], I) else next(iter(re.finditer(_HOW_LONG.pattern + r" (?:since|after|from|out from|post|past)\b", s[:m.start()], I)), None)
        if when:
            want, slack = _days(when)
            if all(abs((chart.day - on).days - want) > slack for on, _, _ in newest):
                out.append(_fact("Last injection", _q(s), file))
                continue
        named = cds.read(m["shot"]).ingredients or (cds.read(x[1]).ingredients if (x := re.match(r"\s*(?:was|with|of)\s+(?:with )?([\w-]+)", s[m.end():])) else frozenset())
        drugs = [cds.read(d).ingredients for _, _, d in newest]
        if named and all(drugs) and re.match(r"(?:intra-?vitreal )?(?:injection|shot)", m["shot"], I) and not any(named & d for d in drugs):
            out.append(_fact("Last injection", _q(s), file))
    return out


def never(text: str, chart: Chart) -> list[dict]:
    """"Never had an injection", and one is on file (for that eye, when an eye is named)."""
    for s, after in _sentences(text):
        for m in _NEVER.finditer(s):
            if ELSEWHERE.search(s) or _BUT.search(s) or _taken_back(after) or sr.CORRECTION.search(s):
                continue
            side = _eyes(re.split(r"[,;]| and ", s[m.end():])[0]) or _eyes(s) or set(EYES)
            kind = "i" if m["naive"] or m["what"][0].lower() in "i" or m["what"].lower().startswith("shot") else "l" if m["what"].lower().startswith("laser") else "s"
            if kind == "s" and re.search(r"\b(?:cataract|glaucoma|retinal)\b", m.group(0), I):
                named = re.search(r"\b(cataract|glaucoma|retinal)\b", m.group(0), I)[1].lower()
                fits = lambda g: re.search({"cataract": r"cataract|phaco", "glaucoma": r"trabec|shunt|glaucoma", "retinal": r"vitrectomy|buckle|retina|detach"}[named], g["name"], I) and _WANT["s"](g)      # noqa: E731
            else:
                fits = _WANT[kind]
            had = sorted((g for g in chart.given if fits(g) and (side & ({"OD", "OS"} if g["eye"] == "OU" else {g["eye"]}))), key=lambda g: g["on"], reverse=True)
            if had:
                g = had[0]
                return [_fact("Earlier treatment", _q(s), f"{g['name']}{' ' + g['drug'] if g['drug'] else ''}{_in(g['eye'])}" + (f", and {len(had) - 1} more" if len(had) > 1 else ""), g["on"])]
    return []


def stopped_before(medications, chart: Chart) -> list[dict]:
    """A drug that is wanted now and was taken off the list before because of a problem ("burning", "did not lower the pressure")."""
    out = []
    for m in medications:
        name = m.name if hasattr(m, "name") else m["name"]
        has = cds.read(name).ingredients
        if not has or cds.only_stops(getattr(m, "sig", None)):
            continue
        for r in chart.stopped:
            if has & cds.read(r["name"]).ingredients and _PROBLEM.search(r["stopped_reason"] or ""):
                out.append(_fact(name, "", f"{r['name']}{_in(r['eye'])} was stopped: {_q(r['stopped_reason'])}", r["on"]))
                break
    return out


_WANTED = re.compile(r"\b(?:start|begin|add|prescribe|switch (?:her |him |them )?to|change to|swap to|try|resume|restart|go back to)\b", I)


def wanted(heard: scribe.ScribeResult, text: str, listed) -> list[scribe.MedDraft]:
    """The drugs the patient is to get: the lines the offline reader made, and those it left as words of the plan (without a plan: in a sentence that begins one)."""
    plan = heard.findings.plan_text or " ".join(s for s, _ in _sentences(text) if _WANTED.search(s) and not sr.PLANNED.match(s) and not re.search(r"\b(?:consider\w*|if|may|might|could|discuss\w*|avoid|not|never|no)\b", s, I))
    have = [m.model_dump() for m in heard.medications]
    more = own_words.not_prescribed(plan, heard.medications, listed)
    return heard.medications + [scribe.MedDraft(name=x["name"], eye=x["eye"], sig=x["sig"] or "") for x in more if not any(x["name"] == h["name"] for h in have)]


def claims(text: str, chart: Chart) -> list[dict]:
    return allergies(text, chart) + last_pressure(text, chart) + last_injection(text, chart) + never(text, chart)


# ---------- the route ----------

class Heard(BaseModel):
    """transcript: the dictated text as it stands. The rest: the note, once there is one, as it stands on the screen."""
    model_config = ConfigDict(extra="forbid")
    transcript: str = Field("", max_length=100_000)
    findings: scribe.Exam | None = None
    billing: scribe.Billing | None = None
    orders: list[scribe.Order] = []
    medications: list[scribe.MedDraft] = []


def _chart(conn, e, lists, past: each_eye.Past) -> Chart:
    pid = e["patient_id"]
    with audit.again(conn):
        gone = audit.read(conn, "medications", conn.execute("SELECT med_id, name, eye, stopped_reason, stopped_at::date AS on FROM medications WHERE patient_id = %s AND status = 'stopped' AND NOT mistake AND stopped_reason <> '' "
                                                             "AND stopped_encounter IS DISTINCT FROM %s ORDER BY stopped_at DESC LIMIT 200", (pid, e["encounter_id"])).fetchall(), "med_id")
    newest = {eye: next(((float(v["findings"][k]), v["on"]) for v in past.visits if not v["amended"] and v["findings"].get(k) is not None), None) for eye, k in (("OD", "iop_od"), ("OS", "iop_os"))}
    return Chart(e["date_of_service"], lists["allergies"], {k: v for k, v in newest.items() if v}, [g for g in past.given if g["on"] < past.day], gone)


def _of_an_eye(facts: list[dict]) -> list[dict]:
    return [_fact(f"{x['eye']}, {x['what']}", x["now"], x["then"], x["on"]) for x in facts]


@app.post("/encounters/{encounter_id}/listen")
def listen(encounter_id: UUID, body: Heard, user=Depends(auth.require_role("provider")), conn=conn_for):
    """What was said, against this patient's chart. Reads only; a fault in here is logged and answers "nothing", never an error in the middle of a dictation."""
    e = _own_open_encounter(conn, encounter_id, user, lock=False)
    with audit.again(conn):
        lists = chart_lists(conn, e["patient_id"], active_only=True)
        tech = scribe_input(conn, e)
        text = deid.mask(body.transcript, e["first_name"], e["last_name"], e["dob"])
        if body.findings:
            text = f"{_latest_draft(conn, e)['transcript']}\n{text}"
    # two people shared this chart once: of whom the old exams and treatments are, nobody has sorted out yet. The drug check and the allergies count all the same
    shared = join_charts.mixed_up(conn, e["patient_id"], "provider")
    past = None if shared else each_eye.history(conn, e)
    chart = _chart(conn, e, lists, past) if past else Chart(e["date_of_service"], lists["allergies"])
    try:
        return {"facts": _facts(e, body, text, lists, tech, chart, past)}
    except Exception as exc:
        log.error("listen: %s", logsafe.error(exc))
        return {"facts": []}


def _facts(e, body: Heard, text: str, lists: dict, tech: dict, chart: Chart, past) -> list[dict]:
    out = []
    if body.findings:
        note, billing, orders, meds = body.findings, body.billing, body.orders, body.medications
    else:
        heard = scribe.offline(text)
        note, billing, orders, meds = heard.findings, heard.billing, heard.orders, wanted(heard, text, lists["medications"])
        # the note does not exist yet, so nobody has looked at its drugs; afterwards the review says it
        for a in drug_check.visit(lists, text, meds, billing.procedures, None, billing.icd10_codes, _plan_words(note), e["dob"], e["date_of_service"]):
            if a["severity"] == "stop":
                out.append(_fact("Drug check", "", a["message"]))
    out = _of_an_eye(each_eye.today({**tech, **note.model_dump()}, billing, orders, past)) + out if billing else out
    return list({x["id"]: x for x in out + claims(text, chart) + stopped_before(meds, chart)}.values())[:6]
