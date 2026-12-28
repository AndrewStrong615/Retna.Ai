"""The visit assistant asked about ALL patients: "Who is above their target pressure?", "Which diabetics have not been dilated in a year?", "Who is on latanoprost?".

  GET /ask-all     a closed set of things that can be counted in rows; the page (web/lib/assistant/allPatients.ts) says which ones a question means

One answer = patients for whom EVERY asked thing holds (a problem on the list, a drug on the list, a number, a treatment, a test not on file, no visit, nothing booked). `line` counts and names nobody,
`how` says how it was counted, `notes` what the count cannot see, `rows` the names, each with the row of the chart that put it there. IT COUNTS ROWS AND CONCLUDES NOTHING: never that something is due, late or
wrong, no order of importance (names stand in the order of the alphabet, treatments newest first), nothing is booked or sent.
"Your patients" = a visit of theirs was signed by the doctor who asks; everybody else's stand behind and are not in the count. A chart that two people may share is never in the count, it is named apart.
`answer` is pure: `get` hands it flat rows, on the server out of `Rows`, in the public demo out of the demo's own store (web/demo_engine/bridge.py), so both say the same.
Doctors only, their own clinic. Every name that is handed out is logged as seen on a list.
"""
import datetime as dt
import re
from typing import Annotated, Literal

from fastapi import Depends, Query
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import audit, auth, cds, db, join_charts, look_up_names, main, treatments, watching
from .main import app, conn_for

CAP = 200                       # names in one answer; the count is always complete
EYE = {"OD": "right eye", "OS": "left eye", "OU": "both eyes"}
WHEN = r"^(?:today|yesterday|(?:this|last) (?:week|month|year)|[1-9]\d{0,2} (?:day|week|month|year)s?)$"
_on = watching._on

# problem: (its name in the answer, its ICD-10 codes, the words of a line without a code). Glaucoma and diabetes are judged by watching.is_a.
PROBLEMS = {
    "glaucoma": ("glaucoma", None, r"glaucoma|\b(?:poag|pacg|ntg|coag)\b"),
    "diabetes": ("diabetes", None, r"diabet|\bt?[12]?dm[12]?\b"),
    "suspect": ("glaucoma suspect", r"H40\.0[0-3]", r"glaucoma suspect|suspect\w* (?:of |for )?glaucoma"),
    "hypertension": ("ocular hypertension", r"H40\.05", r"ocular hypertension|\boht\b"),
    "responder": ("steroid responder", r"H40\.04", r"steroid[- ]respon\w+"),
    "amd": ("macular degeneration", r"H35\.3[0-2]", r"macular degeneration|\ba?r?md\b(?<!\bmd)"),
    "wet amd": ("wet macular degeneration", r"H35\.32", r"(?:wet|neovascular|exudative) (?:a?r?md|(?:age[- ]related )?macular degeneration)|\bnv?amd\b"),
    "dry amd": ("dry macular degeneration", r"H35\.31", r"(?:dry|non-?exudative) (?:a?r?md|(?:age[- ]related )?macular degeneration)"),
    "retinopathy": ("diabetic retinopathy", r"E(?:08|09|10|11|13)\.3[1-5]", r"diabetic retinopathy|\bn?pdr\b"),
    "edema": ("diabetic macular edema", r"E(?:08|09|10|11|13)\.3(?:1|[2-5])1", r"diabetic macular edema|\bc?s?dme\b"),
    "occlusion": ("retinal vein occlusion", r"H34\.8[13]", r"vein occlusion|\b[bc]?rvo\b"),
    "cataract": ("cataract", r"H25\.|H26\.(?!4)|E(?:08|09|10|11|13)\.36", r"cataract|nuclear sclerosis"),
    "dry eye": ("dry eye", r"H04\.12|H16\.22|M35\.01", r"dry eyes?|sicca"),
    "uveitis": ("uveitis", r"H20\.|H44\.11|H30\.", r"uveitis|iritis"),
    "membrane": ("epiretinal membrane", r"H35\.37", r"epiretinal membrane|macular pucker|\berm\b"),
    "keratoconus": ("keratoconus", r"H18\.6", r"keratoconus"),
}
_NOT_SURE = re.compile(r"\?|\b(?:no|not|without|denies|denied|suspect\w*|possib\w+|probabl\w+|rule|r/o|vs|versus|family|fhx?|mother\w*|father\w*|mom\w*|dad\w*|sister\w*|brother\w*|parent\w*|sibling\w*|aunt|uncle|grand\w+|relatives?|son|daughter|history|h/?o|hx|s/p|status|post|after|removed|resolved|surgery|extraction|risk|screen\w*|eval\w*|early signs)\b", re.I)

# tests on file: (how the answer calls it, the kinds that count)
TESTS = {"dilated": ("dilating drops or exam of the retina", {"dilated", "retina"}), "retina": ("exam or photo of the retina", {"retina", "fundus_photo"}), "oct": ("OCT", {"oct_macula", "oct_nerve"}),
         "field": ("visual field", {"visual_field"}), "photo": ("photo of the retina", {"fundus_photo"})}

INJECTION, LASER = {"67028", "68200", "67515", "67516", "67500"}, {"67210", "67228", "66821", "66761", "65855", "67145", "67220", "67221", "66762", "66710", "65860", "67105"}
# treatment: (one, several, its codes, how an order for it reads)
GIVEN = {
    "injection": ("injection", "injections", lambda c: c in INJECTION, r"\binject\w*|\bivi\b|\bintravitreal"),
    "laser": ("laser", "lasers", lambda c: c in LASER, r"\blasers?\b|\bslt\b|\balt\b|\byag\b|\bprp\b|\blpi\b|iridotomy|capsulotomy|trabeculoplasty|photocoag\w*"),
    "surgery": ("operation", "operations", lambda c: bool(c) and c not in INJECTION | LASER, r"\bsurger(?:y|ies)\b|\boperat(?:ion|e)\b|phaco\w*|\bce ?/ ?iol\b|(?:cataract|lens) (?:extraction|removal)|\w+ectomy\b|\w*plasty\b(?<!trabeculoplasty)|\bppv\b|\bd[ms]a?ek\b|\bmigs\b|\bi?stents?\b|\bshunt\b|\bexcis\w+|\brepair\b"),
    "cataract": ("cataract operation", "cataract operations", lambda c: c in {"66984", "66982", "66987", "66988", "66983", "66989", "66991"}, r"cataract|phaco\w*|\bce ?/ ?iol\b|lens (?:extraction|removal)"),
    "slt": ("SLT", "SLTs", lambda c: c == "65855", r"\bs\.?l\.?t\b|trabeculoplasty"),
    "yag": ("YAG capsulotomy", "YAG capsulotomies", lambda c: c == "66821", r"\byag\b(?! (?:pi|lpi|irid\w*))|capsulotomy"),
    "prp": ("panretinal laser", "panretinal lasers", lambda c: c == "67228", r"\bprp\b|pan-?retinal"),
    "lpi": ("laser iridotomy", "laser iridotomies", lambda c: c == "66761", r"\blpi\b|iridotomy"),
}
# an order that only has to do with a treatment
_ABOUT_IT = re.compile(r"\b(?:clearance|consent\w*|pre-? ?op\w*|biomet\w*|iol ?master|a-?scan|calculation\w*|measure\w*|eval\w*|consult\w*|discuss\w*|opinion|candida\w*|post-? ?op\w*|after|since|following|status|s/p|cost\w*|quote|auth\w*|insurance|results?|records?|report|h ?& ?p|ekg|ecg|labs?|clearances?|ride|transport\w*|drops? (?:for|before)|cancel\w*|no)\b", re.I)


class Ask(BaseModel):
    """What must hold for a patient to be in the answer. `when` belongs to the one thing of `given`, `seen`, `above`, `untested`, `away` that is asked."""
    model_config = ConfigDict(extra="forbid")
    problem: Literal[tuple(PROBLEMS)] | None = None
    drug: Annotated[str, Field(min_length=3, max_length=60)] | None = None           # on the medication list
    allergy: Annotated[str, Field(min_length=3, max_length=60)] | None = None
    target: bool = False                                                               # the last signed pressure is above the target on file
    above: Annotated[int, Field(ge=1, le=80)] | None = None
    given: Literal[tuple(GIVEN)] | None = None
    of: Annotated[str, Field(min_length=3, max_length=60)] | None = None             # the drug that was given
    seen: bool = False
    untested: Literal[tuple(TESTS)] | None = None
    away: bool = False
    unbooked: bool = False
    referrals: bool = False
    planned: Literal[tuple(GIVEN)] | None = None
    when: Annotated[str, Field(pattern=WHEN)] | None = None
    count: bool = False                                                                # "how many injections": the treatments or visits are counted, not the patients

    @model_validator(mode="after")
    def _one_time(self):
        timed = [k for k in ("given", "seen", "above", "untested", "away") if getattr(self, k)]
        if len(timed) > 1:
            raise ValueError("one period, one thing it belongs to")
        if self.when and not timed or self.of and not self.given or self.count and not (self.given or self.seen):
            raise ValueError("not a question this list can answer")
        if not timed and not any((self.problem, self.drug, self.allergy, self.target, self.unbooked, self.referrals, self.planned)):
            raise ValueError("nothing is asked")
        return self


def span(when: str, today: dt.date) -> tuple[dt.date, dt.date]:
    """First and last day. Weeks begin on Sunday; "3 months" goes back from today to the same date."""
    week, month, year = today - dt.timedelta(days=(today.weekday() + 1) % 7), today.replace(day=1), today.replace(month=1, day=1)
    day = dt.timedelta(days=1)
    fixed = {"today": (today, today), "yesterday": (today - day, today - day), "this week": (week, today), "last week": (week - 7 * day, week - day), "this month": (month, today),
             "last month": ((month - day).replace(day=1), month - day), "this year": (year, today), "last year": (year.replace(year=year.year - 1), year - day)}
    if when in fixed:
        return fixed[when]
    n, unit = when.split()
    if unit[0] in "dw":
        return today - int(n) * (7 if unit[0] == "w" else 1) * day, today
    months = today.year * 12 + today.month - 1 - int(n) * (12 if unit[0] == "y" else 1)
    first = dt.date(max(months // 12, 1), months % 12 + 1, 1)
    last = ((first + 31 * day).replace(day=1) - day).day
    return first.replace(day=min(today.day, last)), today


def _during(since, until, today) -> str:
    return f"on {_on(since)}" if since == until else f"since {_on(since)}" if until == today else f"from {_on(since)} to {_on(until)}"


def has_problem(key: str, p: dict) -> bool | None:
    """True, False, or None: the line has no code and its words may speak of it."""
    _, codes, words = PROBLEMS[key]
    if p["code"]:
        return watching.is_a(key, p) if codes is None else bool(re.match(codes, _dotted(p["code"])))
    text = p["description"] or ""
    if not re.search(words, text, re.I):
        return False
    return (watching.is_a(key, p) if codes is None else not _NOT_SURE.search(re.sub(words, " ", text, flags=re.I))) or None


def _dotted(code: str) -> str:
    c = code.upper().replace(".", "")
    return f"{c[:3]}.{c[3:]}"


def holds(asked: str, line: str) -> bool:
    """Is the asked drug (any brand of it, or any drug of a named family) in this line? A medicine of the body goes by its two or three names (look_up_names); any other name is looked for as a word."""
    a, b = cds.read(asked), cds.read(line)
    if a.ingredients:
        return a.ingredients <= b.ingredients
    if a.families:
        return bool(a.families & cds._families(b))
    return bool(re.search(_other_names(asked) or rf"\b{re.escape(asked.strip())}\b", line, re.I))


def _other_names(asked: str) -> str | None:
    """Flomax = tamsulosin."""
    return next((rf"\b(?:{a})(?!\w)" for a in look_up_names.ALIKE if re.search(rf"^(?:{a})$", asked.strip(), re.I)), None)


def _by_word(asked: str) -> str | None:
    r = cds.read(asked)
    return None if r.ingredients or r.families or _other_names(asked) else f"“{asked.strip()}” was looked for as a word: another name of the same thing is not found."


def _called(asked: str) -> str:
    r = cds.read(asked)
    name = " + ".join(sorted(r.ingredients))
    return f"{name} (any brand)" if name else asked.strip()


def _names(rows, one, more) -> str:
    return f"{len(rows)} {one if len(rows) == 1 else more}"


def _treated(t) -> str:
    return ", ".join(filter(None, (t["name"], EYE.get(t["eye"]), t["drug"] or ("drug not recorded" if t["code"] in treatments.NEEDS_DRUG else None), _on(t["done_on"]))))


def _exam(v) -> set:
    """What the boxes of one visit show was done: the same rule as the assistant's lines over the years (watching.py)."""
    seen = {"dilated"} if v["dilated"] else set()
    return seen | ({"retina"} if any(set(re.findall(r"[a-z0-9]+", x.lower())) - watching._UNSEEN for x in v["boxes"] if x) else set())


def answer(a: Ask, get, me: str, today: dt.date) -> dict:
    how, notes = [], []
    has: dict | None = None               # patient -> [(what stands there, table, id, day, doctor)]
    unsure = set()                        # nobody can count these by a rule: named apart with the entry, if everything else holds

    def keep(found: dict, said: str, maybe: dict | None = None):
        nonlocal has
        how.append(said)
        more = {p: x for p, x in (maybe or {}).items() if p not in found}
        unsure.update(more)
        found = {**found, **more}
        has = {p: [*(has or {}).get(p, []), *x] for p, x in found.items() if has is None or p in has}

    def by(rows, line) -> dict:
        out: dict = {}
        for r in rows:
            out.setdefault(r["patient_id"], []).append(line(r))
        return out

    since, until = span(a.when, today) if a.when else (None, today)
    if a.problem:
        rows = [(has_problem(a.problem, p), p) for p in get("problems")]
        shown = lambda p: (p["description"] or p["code"], "problems", p["problem_id"], None, None)      # noqa: E731
        name = PROBLEMS[a.problem][0]
        keep(by([p for yes, p in rows if yes], shown), f"{name} on the problem list", by([p for yes, p in rows if yes is None], shown))
        if a.problem == "glaucoma":
            notes.append("Glaucoma suspects and ocular hypertension are not in this count.")
    if a.drug:
        injected = bool(treatments.heard(a.drug))      # "on Eylea" is said of drugs that stand on no medication list
        meds = [m for m in get("meds") if holds(a.drug, m["name"])]
        found = by([m for m in meds if not watching._PAST.search(m["name"])], lambda m: (" ".join(filter(None, (m["name"], EYE.get(m["eye"]), m["sig"]))), "medications", m["med_id"], None, None))
        over = by([m for m in meds if watching._PAST.search(m["name"])], lambda m: (m["name"], "medications", m["med_id"], None, None))
        if injected:
            year = span("1 year", today)[0]
            for t in sorted(get("treatments", since=year), key=lambda t: t["done_on"], reverse=True):
                if t["done_on"] and year <= t["done_on"] <= today and t["drug"] and holds(a.drug, t["drug"]) and not any(x[1] == "treatments" for x in found.get(t["patient_id"], [])):
                    found.setdefault(t["patient_id"], []).append((_treated(t), "treatments", t["treatment_id"], None, None))
        keep(found, f"{_called(a.drug)} on the medication list" + (f" or given here since {_on(year)}" if injected else ""), over)
        notes += ["The medication list says what was ordered or reported, not what the patient takes.", _by_word(a.drug)]
    if a.allergy:
        def allergic(x):
            bad = cds._as_typed(x["substance"])[0]
            want = cds.read(a.allergy)
            return bool(want.ingredients and want.ingredients <= bad.ingredients or want.families & (bad.families | cds._families(bad)) or not (want.ingredients or want.families) and re.search(rf"\b{re.escape(a.allergy)}\b", x["substance"], re.I))
        rows = get("allergies")
        found = by([x for x in rows if allergic(x)], lambda x: (f"Allergy: {x['substance']}" + (f" ({x['reaction']})" if x["reaction"] else ""), "allergies", x["allergy_id"], None, None))
        keep(found, f"an allergy to {_called(a.allergy)} on file")
        notes.append(_by_word(a.allergy))
    if a.target or a.above and not a.when:
        # the newest signed number of each eye, whichever visit that was
        last: dict = {}
        for v in get("iops"):
            for eye, n in (("OD", v["od"]), ("OS", v["os"])):
                k = (v["patient_id"], eye)
                if n is not None and (k not in last or (v["on"], v["at"]) > last[k][0]):
                    last[k] = ((v["on"], v["at"]), n, v)
        goal: dict = {}
        for t in sorted(get("targets"), key=lambda t: (t["set_at"], str(t["target_id"]))):
            goal[t["patient_id"], t["eye"]] = t["mmhg"]
        star = lambda v: ", note corrected later" if v["corrected"] else ""      # noqa: E731
        if a.target:
            found = {}
            for (pid, eye), (_, n, v) in sorted(last.items(), key=lambda x: (str(x[0][0]), x[0][1])):
                if goal.get((pid, eye)) is not None and n > goal[pid, eye]:
                    found.setdefault(pid, []).append((f"{EYE[eye]} {n}, target {goal[pid, eye]} ({_on(v['on'])}{star(v)})", "encounters", v["encounter_id"], None, None))
            keep(found, "the last signed pressure above the target on file, in either eye")
            set_for = {p for (p, _), g in goal.items() if g is not None}
            notes.append(f"Only a chart with a target typed in can be here: {_names(set_for, 'chart has', 'charts have')} one.")
        if a.above:
            found = {}
            for (pid, eye), (_, n, v) in sorted(last.items(), key=lambda x: (str(x[0][0]), x[0][1])):
                if n > a.above:
                    found.setdefault(pid, []).append((f"{EYE[eye]} {n} ({_on(v['on'])}{star(v)})", "encounters", v["encounter_id"], None, None))
            keep(found, f"the last signed pressure above {a.above}, in either eye")
    if a.above and a.when:
        rows = [(v, [f"{EYE[e]} {n}" for e, n in (("OD", v["od"]), ("OS", v["os"])) if n is not None and n > a.above]) for v in get("iops", since=since) if since <= v["on"] <= until]
        rows.sort(key=lambda x: (x[0]["on"], x[0]["at"]), reverse=True)
        found = {}
        for v, high in rows:
            if high:
                found.setdefault(v["patient_id"], []).append((f"{', '.join(high)} ({_on(v['on'])}{', note corrected later' if v['corrected'] else ''})", "encounters", v["encounter_id"], v["on"], None))
        keep(found, f"a signed pressure above {a.above} {_during(since, until, today)}")
        if until == today:
            notes.append("Visits that are not signed yet are not counted.")
    if a.given:
        since = since or span("1 year", today)[0]
        one, more, fits, _ = GIVEN[a.given]
        rows = [t for t in get("treatments", since=since) if t["done_on"] and since <= t["done_on"] <= until and (fits(t["code"]) if t["code"] else re.search(GIVEN[a.given][3], t["name"], re.I)) and (not a.of or t["drug"] and holds(a.of, t["drug"]))]
        elsewhere = [t for t in rows if not t["doctor"]]
        rows = sorted((t for t in rows if t["doctor"]), key=lambda t: (t["done_on"], str(t["treatment_id"])), reverse=True)
        keep(by(rows, lambda t: (_treated(t), "treatments", t["treatment_id"], t["done_on"], t["doctor"])), f"{one}{f' of {_called(a.of)}' if a.of else ''} recorded at a signed visit {_during(since, until, today)}")
        if elsewhere:
            notes.append(f"{_names(elsewhere, 'entry', 'entries')} typed in by hand (given elsewhere, or before this program) {'is' if len(elsewhere) == 1 else 'are'} not counted.")
        blank = [t for t in get("treatments", since=since) if a.of and t["done_on"] and since <= t["done_on"] <= until and t["doctor"] and fits(t["code"] or "") and not t["drug"] and t["code"] in treatments.NEEDS_DRUG]
        if blank:
            notes.append(f"{_names(blank, 'injection has', 'injections have')} no drug recorded and {'is' if len(blank) == 1 else 'are'} not counted.")
        if a.given == "surgery":
            notes.append("Every procedure that is no injection and no laser counts as an operation.")
    if a.seen:
        since = since or span("1 year", today)[0]
        rows = [v for v in get("seen", since=since) if since <= v["on"] <= until]
        rows.sort(key=lambda v: (v["on"], str(v["encounter_id"])), reverse=True)
        keep(by([v for v in rows if v["signed"]], lambda v: (f"visit {_on(v['on'])}", "encounters", v["encounter_id"], v["on"], v["doctor"])), f"a signed visit {_during(since, until, today)}")
        waiting = [v for v in rows if not v["signed"] and v["doctor"] == me]
        if waiting:
            notes.append(f"{_names(waiting, 'visit of yours is', 'visits of yours are')} not signed yet and not counted.")
    visits = get("visits")
    came: dict = {}
    for v in visits:
        came[v["patient_id"]] = max(came.get(v["patient_id"], dt.date.min), v["on"])
    if a.untested:
        since = since or span("1 year", today)[0]
        what, kinds = TESTS[a.untested]
        if has is None:                    # of whom? Of the patients who still come
            year = span("1 year", today)[0]
            keep({p: [] for p, on in came.items() if on >= year}, f"a visit here since {_on(year)}")
        newest, report = {}, {}
        for t in get("tests", kinds=kinds):
            if t["patient_id"] not in has:
                continue
            if t["kind"] == "outside_report":
                report[t["patient_id"]] = max(report.get(t["patient_id"], dt.date.min), t["on"])
            elif t["patient_id"] not in newest or t["on"] > newest[t["patient_id"]]:
                if t["kind"] in kinds or t["kind"] == "boxes" and _exam(t) & kinds:
                    newest[t["patient_id"]] = t["on"]
        keep({p: [((f"last {what} {_on(newest[p])}" if p in newest else f"no {what} on file here") + (f", report from outside filed {_on(report[p])}" if report.get(p, dt.date.min) >= since else ""), None, None, None, None)]
              for p in has if newest.get(p, dt.date.min) < since}, f"no {what} stored, recorded or billed here {_during(since, today, today)}")
        notes.append("A test done elsewhere, or one that stands only in the words of a note, is not seen by this count.")
    if a.away:
        since = since or span("1 year", today)[0]
        keep({p: [(f"last visit {_on(on)}", None, None, None, None)] for p, on in came.items() if on < since}, f"no visit here {_during(since, today, today)}")
        notes.append("Nobody writes down here who moved away or died.")
    if a.referrals:
        rows = sorted((t for t in get("tasks") if t["kind"] == "referral" and t["status"] == "open"), key=lambda t: (t["made"], str(t["task_id"])))
        keep(by(rows, lambda t: (f"{t['title']}, ordered {_on(t['made'])}", "tasks", t["task_id"], None, None)), "a referral that is open: no report filed")
        notes.append("Whether a referral went out, or the patient went there, is not in this count.")
    if a.planned:
        _, more, fits, words = GIVEN[a.planned]
        done = by([t for t in get("treatments") if t["done_on"] and (fits(t["code"]) if t["code"] else re.search(words, t["name"], re.I))], lambda t: (t["eye"], t["done_on"]))
        found, closed = {}, {}
        for t in sorted(get("tasks"), key=lambda t: (t["made"], str(t["task_id"]))):
            if t["kind"] not in ("order", "referral") or t["status"] == "cancelled" or not re.search(words, t["title"], re.I):
                continue
            after = {eye for eye, on in done.get(t["patient_id"], []) if on >= t["made"]}
            left = {"OD", "OS"} - after if t["eye"] == "OU" else {t["eye"]} - after if t["eye"] in ("OD", "OS") else set() if after else {None}
            if "NA" in after or "OU" in after or not left:
                continue
            eye = EYE.get("OU" if len(left) == 2 else next(iter(left)))
            row = (f"{t['title']}{f' ({eye})' if eye and eye not in t['title'].lower() else ''}, ordered {_on(t['made'])}", "tasks", t["task_id"], None, None)
            if t["status"] == "done":
                closed.setdefault(t["patient_id"], []).append((f"{row[0]}; closed" + (f": “{t['resolution']}”" if t["resolution"] else ""), *row[1:]))
            elif _ABOUT_IT.search(t["title"]):      # "Clearance for cataract surgery": is the operation itself ordered?
                closed.setdefault(t["patient_id"], []).append(row)
            else:
                found.setdefault(t["patient_id"], []).append(row)
        keep(found, f"an open order or referral for {'an' if GIVEN[a.planned][0][0] in 'aeio' else 'a'} {GIVEN[a.planned][0]}, and none recorded here since", closed)
        notes.append("A plan that was never made an order is not seen by this count.")
    ahead: dict = {}
    for x in get("ahead"):
        if x["on"] >= today and (x["patient_id"] not in ahead or x["on"] < ahead[x["patient_id"]]["on"]):
            ahead[x["patient_id"]] = x
    if a.unbooked:
        if has is None:                    # "Which patients have no return visit?"
            year = span("1 year", today)[0]
            keep({p: [] for p, on in came.items() if on >= year}, f"a visit here since {_on(year)}")
        keep({p: [] for p in has if p not in ahead}, "no visit booked")

    # ---------- whose patients, and in which order ----------
    signed: dict = {}
    for v in visits:
        if v["signed"]:
            signed.setdefault(v["patient_id"], []).append(v)
    doctors = {str(d["user_id"]): d["full_name"] for d in get("doctors")}
    mixed = set() if a.count else set(get("mixed"))
    own, others, apart = {}, {}, {}
    for p, x in has.items():
        by_me = [e for e in x if e[4] is None or e[4] == me] if a.given or a.seen else x
        is_mine = any(e[4] == me for e in x) if a.given or a.seen else any(v["provider_id"] == me for v in signed.get(p, []))
        (apart if p in mixed or p in unsure else own if is_mine else others)[p] = by_me if is_mine else x
    if a.count:
        acts, more = [e for x in own.values() for e in x if e[1] in ("treatments", "encounters") and e[4]], (GIVEN[a.given][:2] if a.given else ("visit", "visits"))
        line = f"{_names(acts, *more)} at your visits, {_names(own, 'patient', 'patients')}." if a.given else f"{_names(acts, 'visit', 'visits')} signed by you, {_names(own, 'patient', 'patients')}."
        if a.given and acts:
            notes.insert(0, "One is counted for each eye.")
        rest = [e for x in has.values() for e in x if e[4] and e[4] != me]
        if rest:
            notes.append(f"{_names(rest, *more)} more {'is' if len(rest) == 1 else 'are'} of other doctors.")
    else:
        line = f"{_names(own, 'patient', 'patients')} of yours."
        if others:
            notes.append(f"{_names(others, 'more patient', 'more patients')} of other doctors {'stands' if len(others) == 1 else 'stand'} behind yours.")
    if apart:
        notes.append(f"{_names(apart, 'patient is', 'patients are')} named apart and not counted, with the reason.")

    ids = [*own, *others, *apart]
    people = {p["patient_id"]: p for p in get("people", ids=ids)}
    name = lambda p: f"{people[p]['last_name']}, {people[p]['first_name']}"      # noqa: E731
    twice = [name(p).casefold() for p in people]
    wanted = {}
    for r in get("returns"):
        if r["patient_id"] not in wanted or r["due_on"] < wanted[r["patient_id"]]["due_on"]:
            wanted[r["patient_id"]] = r

    def row(p, x, tag=None):
        x = list(dict.fromkeys(x))
        days = [e[3] for e in x if e[3]]
        text = [e[0] for e in x]
        if len(text) > 6:
            text = [*text[:5], f"{len(text) - 5} more"]
        next_one = ahead.get(p)
        text.append(("here today" if next_one["here"] else f"booked {_on(next_one['on'])}") if next_one else "nothing booked" + (f", return visit wanted by {_on(wanted[p]['due_on'])}" if p in wanted else ""))
        return {"patient_id": str(p), "name": name(p) + (f" (born {_on(people[p]['dob'])})" if twice.count(name(p).casefold()) > 1 else ""), "text": " · ".join(text), "tag": tag, "on": max(days).isoformat() if days else None,
                "read": [(e[1], str(e[2])) for e in x if e[1]] + ([(next_one["table"], str(next_one["id"]))] if next_one else [("recalls", str(wanted[p]["recall_id"]))] if p in wanted else [])}

    def of(p):
        x = max((v for v in signed.get(p, [])), key=lambda v: (v["on"], str(v["provider_id"])), default=None)
        return doctors.get(str(x["provider_id"])) if x else "no signed visit here"

    def ordered(group):
        first = sorted(group, key=lambda p: (name(p).casefold(), str(p)))
        return sorted(first, key=lambda p: max((e[3] for e in group[p] if e[3]), default=dt.date.min), reverse=True) if a.given or a.seen else first

    rows = [row(p, own[p]) for p in ordered(own)[:CAP]]
    rows += [row(p, others[p], doctors.get(str(next((e[4] for e in others[p] if e[4]), None))) or of(p) or "another doctor") for p in ordered(others)[:CAP - len(rows)]]
    rows += [row(p, apart[p], "two people may share this chart" if p in mixed else "not counted, please look") for p in sorted(apart, key=lambda p: (name(p).casefold(), str(p)))[:CAP - len(rows)]]
    if len(rows) < len(ids):
        notes.append(f"Names: the first {len(rows)} of {len(ids)}.")
    return {"line": line, "how": how, "notes": [n for n in notes if n], "rows": rows}


# ---------- the rows on the server ----------

SIGNED = "e.status IN ('signed', 'billed')"
CAME = f"({SIGNED} OR e.status <> 'cancelled' AND NOT {main.PATIENT_LEFT})"      # the longer half is asked about unsigned visits only
CORRECTED = "EXISTS (SELECT 1 FROM notes n WHERE n.encounter_id = e.encounter_id AND n.kind = 'amendment' AND n.content->'glasses' IS NULL)"
_BOXES = ", ".join(f"f.{b}_{s}" for b in watching.BEHIND for s in ("od", "os"))
# of a joined chart nothing stays behind but list entries that stand word for word on the kept one, too (the hidden chart is not in `patients`: row-level security)
_KEPT = "AND patient_id IN (SELECT patient_id FROM patients)"
SQL = {
    "problems": f"SELECT problem_id, patient_id, code, description FROM problems WHERE status = 'active' {_KEPT} ORDER BY recorded_at, problem_id",
    "meds": f"SELECT med_id, patient_id, name, eye, sig FROM medications WHERE status = 'active' {_KEPT} ORDER BY recorded_at, med_id",
    "allergies": f"SELECT allergy_id, patient_id, substance, reaction FROM allergies WHERE removed_at IS NULL {_KEPT} ORDER BY recorded_at, allergy_id",
    "iops": f"SELECT e.patient_id, e.encounter_id, e.date_of_service AS on, e.created_at AS at, f.iop_od AS od, f.iop_os AS os, {CORRECTED} AS corrected FROM encounters e JOIN clinical_findings f USING (encounter_id) "
            f"WHERE {SIGNED} AND (f.iop_od IS NOT NULL OR f.iop_os IS NOT NULL) AND e.date_of_service >= %(since)s",
    "targets": "SELECT target_id, patient_id, eye, mmhg, set_at FROM iop_targets",
    "treatments": "SELECT t.treatment_id, t.patient_id, t.code, t.name, t.eye, t.drug, t.done_on, e.provider_id AS doctor FROM treatments t LEFT JOIN encounters e ON e.encounter_id = t.encounter_id WHERE t.removed_at IS NULL AND t.done_on >= %(since)s",
    "seen": f"SELECT e.encounter_id, e.patient_id, e.date_of_service AS on, e.provider_id AS doctor, {SIGNED} AS signed FROM encounters e WHERE {CAME} AND e.date_of_service >= %(since)s",
    # the newest day per patient and doctor: `answer` only takes the newest
    "visits": f"SELECT e.patient_id, e.provider_id, {SIGNED} AS signed, max(e.date_of_service) AS on FROM encounters e WHERE {CAME} GROUP BY 1, 2, 3",
    "tests": "SELECT e.patient_id, 'boxes' AS kind, e.date_of_service AS on, f.dilation_time IS NOT NULL AS dilated, "
             f"ARRAY[{_BOXES}] AS boxes FROM encounters e JOIN clinical_findings f USING (encounter_id) WHERE e.status <> 'cancelled' AND %(kinds)s && ARRAY['dilated', 'retina'] AND (f.dilation_time IS NOT NULL OR coalesce({_BOXES}) IS NOT NULL) "
             "UNION ALL SELECT s.patient_id, s.kind, coalesce(s.study_local::date, s.study_at::date, v.date_of_service, s.created_at::date), false, NULL FROM imaging_studies s LEFT JOIN encounters v ON v.encounter_id = s.encounter_id "
             "WHERE (s.kind = ANY(%(kinds)s) OR s.kind = 'outside_report') AND EXISTS (SELECT 1 FROM imaging_instances i WHERE i.study_id = s.study_id AND i.status = 'stored') "
             "UNION ALL SELECT e.patient_id, %(codes)s::jsonb->>left(x->>'code', 5), e.date_of_service, false, NULL FROM billing_claims c JOIN encounters e USING (encounter_id) CROSS JOIN jsonb_array_elements(c.cpt_codes) x "
             "WHERE c.superseded_at IS NULL AND c.frequency_code <> '8' AND %(codes)s::jsonb ? left(x->>'code', 5)",
    "tasks": "SELECT task_id, patient_id, kind, title, eye, status, created_at::date AS made, resolution FROM tasks WHERE kind IN ('order', 'referral')",
    "ahead": f"SELECT a.patient_id, a.starts_at::date AS on, false AS here, 'appointments' AS table, a.appointment_id AS id FROM appointments a WHERE a.status = 'scheduled' AND a.starts_at::date >= current_date AND NOT EXISTS (SELECT 1 FROM encounters e WHERE {main.SEEN_WITHOUT_DESK}) "
             f"UNION ALL SELECT e.patient_id, e.date_of_service, true, 'encounters', e.encounter_id FROM encounters e WHERE e.date_of_service = current_date AND e.status IN ('queued', 'in-progress') AND NOT {main.LEFT_UNSEEN} ORDER BY 2, 3 DESC, 5",
    "returns": "SELECT recall_id, patient_id, due_on FROM recalls WHERE status = 'due' ORDER BY due_on, recall_id",
    "doctors": "SELECT user_id, full_name FROM users",
    "people": "SELECT patient_id, first_name, last_name, dob FROM patients WHERE patient_id = ANY(%(ids)s)",
}


def rows_of(conn):
    """`get` for `answer`. since / kinds / ids only save time: `answer` judges every row itself."""
    kept: dict = {}
    conn.execute("SET LOCAL jit = off")      # compiling the long conditions took longer (half a second) than reading 20,000 visits

    def get(name, since=None, kinds=None, ids=None):
        if name == "mixed":
            return [r["patient_id"] for r in join_charts.shared(conn)]
        key = (name, since, tuple(sorted(kinds or ())))
        if key not in kept or ids is not None:
            codes = {c: k for c, k in watching.CODES.items() if k in (kinds or ())}
            rows = conn.execute(SQL[name], {"since": since or dt.date(1900, 1, 1), "kinds": sorted(kinds or ()), "codes": Jsonb(codes), "ids": ids}).fetchall()
            kept[key] = [{k: str(v) if k in ("doctor", "provider_id") and v else v for k, v in r.items()} for r in rows]
        return kept[key]
    return get


@app.get("/ask-all")
def ask_all(asked: Annotated[Ask, Query()], user=Depends(auth.require_role("provider")), conn=conn_for):
    out = answer(asked, rows_of(conn), str(user["sub"]), db.today(conn))
    for r in out["rows"]:
        r["read"].append(("patients", r["patient_id"]))
    for table in sorted({t for r in out["rows"] for t, _ in r["read"]}):
        audit.read(conn, table, [{"id": i, "patient_id": r["patient_id"]} for r in out["rows"] for t, i in r["read"] if t == table], "id")
    for r in out["rows"]:
        del r["read"]
    return out
