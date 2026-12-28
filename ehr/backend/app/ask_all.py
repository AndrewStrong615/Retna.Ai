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

from . import audit, auth, cds, db, join_charts, look_up_names, main, may_have, scan_orders, told_meds, treatments, watching
from .main import app, conn_for

CAP = 200                       # names in one answer; the count is always complete
EYE = {"OD": "right eye", "OS": "left eye", "OU": "both eyes"}
WHEN = r"^(?:today|yesterday|(?:this|last) (?:week|month|year)|[1-9]\d{0,2} (?:day|week|month|year)s?)$"
_on = watching._on

# "timolol (discontinue)", "HOLD", "not taking": a line of the list that may speak of a drug the patient does not take. "Allergy drops" are drops.
_OFF = re.compile(watching._PAST.pattern.replace(r"\ballerg", r"\ballerg(?!y (?:eye )?drops?)") + r"|\bdiscontinu\w*|\bd/?c(?:'?e?d)?\b|\b(?:on )?hold\b|\bheld\b|\bstop\b|\bquit\b|\b(?:no|not|off|declin\w*|refus\w*|intoleran\w*|if|when|switched|replaced|ran out|completed|finished|previous(?:ly)?|old|tried|failed|expired|contraindicated|avoid|inactive|prior|changed to)\b(?! preserv)", re.I)
# ... and in the directions, where "stop after a week" is part of a course
_OVER = re.compile(r"\b(?:stopped|discontinued|d/c'?e?d|on hold|not taking|no longer|switched|replaced by)\b", re.I)
# problem: (its name in the answer, its ICD-10 codes, the words of a line without a code). Glaucoma and diabetes are judged by watching.is_a.
PROBLEMS = {
    "glaucoma": ("glaucoma", None, r"glaucoma|" + watching._NAMES["glaucoma"][0].pattern),
    "diabetes": ("diabetes", None, r"diabet|\bt?[12]?dm[12]?\b|" + watching._NAMES["diabetes"][0].pattern),
    "suspect": ("glaucoma suspect", r"H40\.0[0-3]", r"(?:glaucoma|\b(?:[pn]?oag|ntg))\W+susp\w*|susp\w*\W+(?:of |for )?(?:open[- ]angle )?(?:glaucoma|(?:[pn]?oag|ntg)\b)"),
    "hypertension": ("ocular hypertension", r"H40\.05", r"ocular (?:hypertension|htn)|\boh?tn?\b(?<!\bot)(?<!\botn)"),
    "responder": ("steroid responder", r"H40\.04", r"steroid[- ]respon\w+"),
    "amd": ("macular degeneration", r"H35\.3[0-2]", r"mac(?:ular|\.)? degen(?:eration|\b)|\b(?:armd|n?w?amd|namd)\b"),
    "wet amd": ("wet macular degeneration", r"H35\.32", r"\b(?:wet|neovascular|exudative)\W+(?:ar?md|(?:age[- ]related )?macular degeneration)|\b(?:nv?|w)amd\b|\b(?:ar?md|macular degeneration)\W+(?:o[dsu]\W+)?(?:wet|neovascular|exudative)\b"),
    "dry amd": ("dry macular degeneration", r"H35\.31", r"\b(?:dry|non-?exudative|atrophic)\W+(?:ar?md|(?:age[- ]related )?macular degeneration)|\b(?:ar?md|macular degeneration)\W+(?:o[dsu]\W+)?(?:dry|non-?exudative)\b"),
    "retinopathy": ("diabetic retinopathy", r"E(?:08|09|10|11|13)\.3[1-5]", r"diabetic retinopathy|\bn?pdr\b|\bbdr\b|(?:\bt?[12]?dm[12]?\b|diabetes).*\bwith retinopathy"),
    "edema": ("diabetic macular edema", r"E(?:08|09|10|11|13)\.3(?:1|[2-5])1", r"diabetic (?:mac(?:ular)? edema|cme)|\b(?:c[is])?dme\b|\bcsme\b"),
    "occlusion": ("retinal vein occlusion", r"H34\.8[13]", r"vein occlusion|\b[bch]?rvo\b"),
    "cataract": ("cataract", r"H25\.|H26\.(?!4)|E(?:08|09|10|11|13)\.36", r"cataract|nuclear sclerosis|\b(?:nsc?|psc)\W+o[dsu]\b"),
    "dry eye": ("dry eye", r"H04\.12|H16\.22|M35\.01", r"dry eyes?|sicca|\bkcs\b"),
    "uveitis": ("uveitis", r"H20\.|H44\.11|H30\.", r"uveitis|iritis|iridocyclitis"),
    "membrane": ("epiretinal membrane", r"H35\.37", r"epiretinal membrane|macular pucker|\berm\b"),
    "keratoconus": ("keratoconus", r"H18\.6", r"keratoconus|\bkcn\b"),
}
# both eyes in one line ("AMD, left eye wet, right eye dry"): the words are there, and not beside each other
_SOMEWHERE = {"wet amd": r"\b(?:wet|neovascular|exudative)\b", "dry amd": r"\b(?:dry|non-?exudative|atrophic)\b"}
_NOT_SURE = re.compile(r"\?|\b(?:no|not|without|denies|denied|suspect\w*|possib\w+|probabl\w+|ruled?|r/o|negative|none|never|wife|husband|spouse|extracted|taken out|converted|pseudophak\w*|sx|op|vs|versus|family|fhx?|mother\w*|father\w*|mom\w*|dad\w*|sister\w*|brother\w*|parent\w*|sibling\w*|aunt|uncle|grand\w+|relatives?|son|daughter|history|h/?o|hx|s/p|status|post|after|removed|resolved|surgery|surg|extrac\w*|operated|peeled|absent|neg|treated|inactive|risk|screen\w*|eval\w*|early signs|myopic|stargardt\w*|juvenile|best|bests|vitelliform|deep|leg|calf|dvt)\b", re.I)

# tests on file: (how the answer calls it, the kinds that count)
TESTS = {"dilated": ("dilating drops or exam of the retina", {"dilated", "retina"}), "retina": ("exam or photo of the retina", {"retina", "fundus_photo"}), "oct": ("OCT", {"oct_macula", "oct_nerve"}),
         "field": ("visual field", {"visual_field"}), "photo": ("photo of the retina", {"fundus_photo"})}

INJECTION, LASER = set(treatments.NEEDS_DRUG), {"67210", "67228", "66821", "66761", "65855", "67145", "67220", "67221", "66762", "66710", "65860", "67105"}
# treatment: (one, several, its codes, how an order for it reads)
GIVEN = {
    "injection": ("injection", "injections", lambda c: c in INJECTION, r"\binject\w*|\bivi\b|\bintravitreal"),
    "laser": ("laser", "lasers", lambda c: c in LASER, r"\blasers?\b|\bslts?\b|\balt\b|\byags?\b|\bprps?\b|\bl?pis?\b|iridotom(?:y|ies)|capsulotomy|trabeculoplasty|photocoag\w*|retinopexy|\bcpc\b|cyclophoto\w*|iridectomy|\bpdt\b|micropulse|endolaser|\bpascal\b"),
    "surgery": ("operation", "operations", lambda c: bool(c) and c not in INJECTION | LASER, r"\bsurger(?:y|ies)\b|\boperat(?:ion|e)\b|\bsx\b|phaco\w*|\bce\b\W*(?:w(?:ith|/)?\W*)?(?:pc)?iol\b|\bceiol\b|\bcat(?:aract)? (?:sx|surg\w*)|(?:cataract|lens) (?:extraction|removal)|transplant\w*|\bdcr\b|\bi ?& ?d\b|\bhydrus\b|\bgatt\b|enucleation|evisceration|tarsorrhaphy|\blasik\b|\bprk\b|\bicl\b|\biol exchange|\becce\b|\bflacs\b|\w+ectomy\b|\w*plasty\b(?<!trabeculoplasty)|\bppv\b|\bd[ms]a?ek\b|\bmigs\b|\bi?stents?\b|\bshunt\b|\bexcis\w+|\brepair\b|\btrab\b|goniotomy|canaloplasty|\b(?:ahmed|baerveldt)\b|\btube\b|\bpkp?\b|\bdalk\b|\bpterygium|cross-?linking|\bcxl\b|\bbuckle\b|\b(?:removal|removing) of\b|\w+ removal\b"),
    "cataract": ("cataract operation", "cataract operations", lambda c: c in {"66984", "66982", "66987", "66988", "66983", "66989", "66991"}, r"cataract|phaco\w*|\bce\b\W*(?:w(?:ith|/)?\W*)?(?:pc)?iol\b|\bceiol\b|\bcat(?:aract)? (?:sx|surg\w*)|lens (?:extraction|removal)"),
    "slt": ("SLT", "SLTs", lambda c: c == "65855", r"\bs\.?l\.?ts?\b|trabeculoplasty"),
    "yag": ("YAG capsulotomy", "YAG capsulotomies", lambda c: c == "66821", r"\byags?\b(?! (?:l?pis?\b|irid\w*))|capsulotomy"),
    "prp": ("panretinal laser", "panretinal lasers", lambda c: c == "67228", r"\bprp\b|pan-?retinal"),
    "lpi": ("laser iridotomy", "laser iridotomies", lambda c: c == "66761", r"\bl?pis?\b|iridotom(?:y|ies)"),
}
_AGAIN = re.compile(r"\b(?:second|2nd|third|3rd|next|another|again|repeat\w*|re-?do|sessions?|stages?|more|further|additional|complet\w+|top[- ]?up|touch|fill|other|fellow|#? ?[2-9] ?(?:of|/))\b", re.I)      # "PRP, second session": the first one does not answer it
# an order that only has to do with a treatment
_ABOUT_IT = re.compile(r"\b(?:clearance|consent\w*|pre-? ?op\w*|biomet\w*|iol ?master|a-?scan|calculation\w*|measure\w*|eval\w*|consult\w*|discuss\w*|opinion|candida\w*|post-? ?op\w*|after|since|following|status|s/p|cost\w*|quote|auth\w*|insurance|results?|records?|report|h ?& ?p|ekg|ecg|labs?|clearances?|ride|transport\w*|drops? (?:for|before)|cancel\w*|declin\w*|refus\w*|defer\w*|(?:on )?hold|secondary|sutures?|stitch\w*|glasses|octs?|fields?|photos?|scans?|no)\b", re.I)


def _eye_in(title: str) -> str | None:
    """The eye an order names in its title only."""
    eyes = {e for e, words in (("OD", r"\bright\b|\bo\.?d\b"), ("OS", r"\bleft\b|\bo\.?s\b"), ("OU", r"\bboth\b|\bbilateral\b|\bo\.?u\b")) if re.search(words, title, re.I)}
    return None if not eyes else "OU" if len(eyes) > 1 else eyes.pop()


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
    if since <= dt.date(1, 1, 2):
        return "on any day"
    return f"on {_on(since)}" if since == until else f"since {_on(since)}" if until == today else f"from {_on(since)} to {_on(until)}"


def has_problem(key: str, p: dict) -> bool | None:
    """True, False, or None: the line has no code and its words may speak of it."""
    _, codes, words = PROBLEMS[key]
    if p["code"]:
        return watching.is_a(key, p) if codes is None else bool(re.match(codes, _dotted(p["code"])))
    text = p["description"] or ""
    if not re.search(words, text, re.I):
        return None if key in _SOMEWHERE and re.search(_SOMEWHERE[key], text, re.I) and re.search(PROBLEMS["amd"][2], text, re.I) else False
    return (watching.is_a(key, p) if codes is None else not _NOT_SURE.search(re.sub(words, " ", text, flags=re.I))) or None


def _dotted(code: str) -> str:
    c = code.upper().replace(".", "")
    return f"{c[:3]}.{c[3:]}"


# products that are asked for by their own name alone: whoever asks for Lumify means no Combigan (as "Susvimo is no Lucentis", worked_out.py)
_OWN = {"lumify": None, "durysta": None, "latisse": None, "idose": None, "kenalog": None, "triesence": None, "xipere": None, "susvimo": None, "ozurdex": None, "iluvien": None, "yutiq": None, "retisert": None, "eylea hd": r"\bhd\b|\b8 ?mg\b"}
# kinds the page can ask for: their members, and names that the drug check does not read
_KIND = [(r"prostaglandins?", frozenset(may_have._MORE.get(m, m) for m in dict(may_have.KINDS)["Prostaglandins"]), r"$^"),
         (r"steroids?", frozenset(i for i, d in cds.DRUGS.items() if "corticosteroid" in d.families), r"\b(?:(?:beta|dexa)methasone|advair|symbicort|budesonide|pulmicort|breo|trelegy|dulera|asmanex|mometasone|qvar|beclomethasone|hydrocortisone|cortisone|clobetasol|cortef|decadron|celestone)\b")]


def _kind(asked: str):
    return next(((m, words) for name, m, words in _KIND if re.fullmatch(name, asked.strip(), re.I)), None)


def holds(asked: str, line: str) -> bool:
    """Is the asked drug (any brand of it, or any drug of a named family) in this line? A medicine of the body goes by its two or three names (look_up_names); any other name is looked for as a word."""
    a, b = cds.read(asked), cds.read(line)
    if own := asked.strip().lower() if asked.strip().lower() in _OWN else None:
        return bool(re.search(_OWN[own] or rf"\b{own}\b", line, re.I)) and a.ingredients <= b.ingredients
    if kind := _kind(asked):
        return bool(kind[0] & b.ingredients or re.search(kind[1], line, re.I) or not b.ingredients and a.families & cds._families(b))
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
    return None if r.ingredients or r.families or _kind(asked) or _other_names(asked) else f"“{asked.strip()}” was looked for as a word: another name of the same thing is not found."


def _called(asked: str) -> str:
    r = cds.read(asked)
    if asked.strip().lower() in _OWN:
        return f"{asked.strip()} (this product alone)"
    if _kind(asked):
        return f"{asked.strip()} (every one we know by name, in any form)"
    name = " + ".join(sorted(r.ingredients))
    return f"{name} (any brand)" if name else asked.strip()


def _names(rows, one, more) -> str:
    return f"{len(rows)} {one if len(rows) == 1 else more}"


def _treated(t) -> str:
    return ", ".join(filter(None, (t["name"], EYE.get(t["eye"]), t["drug"] or ("drug not recorded" if t["code"] in treatments.NEEDS_DRUG else None), _on(t["done_on"]))))


_NOT_LOOKED = re.compile(r"\b(?:declin\w+|refus\w+|unable|defer\w*|n/?e|n/?v|see optos|not (?:done|checked|seen|examined|dilated|performed|assessed|visible|visuali[sz]ed)|no (?:\w+ )?(?:view|dilation|exam)|will dilate)\b", re.I)


def _exam(v) -> set:
    """What the boxes of one visit show was done: the same rule as the assistant's lines over the years (watching.py), and "patient declines dilation" is no exam."""
    seen = {"dilated"} if v["dilated"] else set()
    return seen | ({"retina"} if any(set(re.findall(r"[a-z0-9]+", x.lower())) - watching._UNSEEN for x in v["boxes"] if x and not _NOT_LOOKED.search(x)) else set())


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
        if a.problem in ("wet amd", "dry amd"):
            notes.append("A line that does not say whether it is wet or dry is not in this count.")
    if a.drug:
        injected = bool(treatments.heard(a.drug))      # "on Eylea" is said of drugs that stand on no medication list
        meds = [m for m in get("meds") if holds(a.drug, m["name"])]
        off = lambda m: _OFF.search(m["name"]) or _OVER.search(m["sig"] or "") or m.get("use_kind") == "not using"      # noqa: E731
        found = by([m for m in meds if not off(m)], lambda m: (" ".join(filter(None, (m["name"], EYE.get(m["eye"]), m["sig"], told_meds.used(m)))), "medications", m["med_id"], None, None))
        over = by([m for m in meds if off(m)], lambda m: (" ".join(filter(None, (m["name"], m["sig"], told_meds.used(m)))), "medications", m["med_id"], None, None))
        if injected:
            year = span("1 year", today)[0]
            given = sorted((t for t in get("treatments", since=year) if t["done_on"] and year <= t["done_on"] <= today and t["drug"]), key=lambda t: (t["done_on"], str(t["treatment_id"])), reverse=True)
            newest: dict = {}
            for t in given:
                newest.setdefault((t["patient_id"], t["eye"]), t)
            for t in given:
                now = newest[t["patient_id"], t["eye"]]
                switched = now["done_on"] > t["done_on"] and not holds(a.drug, now["drug"])      # Eylea in February, Vabysmo since June
                into = over if switched else found
                if holds(a.drug, t["drug"]) and not any(x[1] == "treatments" for x in into.get(t["patient_id"], [])):
                    into.setdefault(t["patient_id"], []).append((_treated(t) + (f"; since then: {_treated(now)}" if switched else ""), "treatments", t["treatment_id"], None, None))
        keep(found, f"{_called(a.drug)} on the medication list" + (f" or given since {_on(year)}" if injected else ""), over)
        notes += ["The medication list says what was ordered or reported, not what the patient takes.", _by_word(a.drug)]
    if a.allergy:
        want = cds.read(a.allergy)
        want = want if want.ingredients != {"penicillin"} else cds.read("penicillins")      # the word means the whole family

        def allergic(x):
            """True, None (another drug of its family, or a line that may deny it) or False."""
            bad, text = cds._as_typed(x["substance"])[0], x["substance"]
            if not (want.ingredients or want.families):
                yes = re.search(rf"\b{re.escape(re.sub(r's$', '', a.allergy))}s?\b", text, re.I)
            elif want.ingredients:
                yes = want.ingredients <= bad.ingredients or (None if cds._families(want) & (bad.families | cds._families(bad)) else False)
            else:
                yes = bool(want.families & (bad.families | cds._families(bad))) and (None if re.search(r"\bsulfur\b", text, re.I) else True)
            return yes and (None if re.search(r"\?|\b(?:no|not|denie[sd]|none|negative|ruled|tolerates?|mother|father|family)\b", text, re.I) else True)
        rows = [(allergic(x), x) for x in get("allergies")]
        line = lambda x: (f"Allergy: {x['substance']}" + (f" ({x['reaction']})" if x["reaction"] else ""), "allergies", x["allergy_id"], None, None)      # noqa: E731
        keep(by([x for yes, x in rows if yes], line), f"an allergy to {_called(a.allergy)} on file", by([x for yes, x in rows if yes is None], line))
        notes.append(_by_word(a.allergy))
    if a.target or a.above and not a.when:
        # the newest signed number of each eye, whichever visit that was; a newer one of a visit that is not signed yet stands beside it
        last, open_ = {}, {}
        for v in get("iops"):
            for eye, n in (("OD", v["od"]), ("OS", v["os"])):
                k, group = (v["patient_id"], eye), last if v["signed"] else open_
                if n is not None and (k not in group or (v["on"], v["at"]) > group[k][0]):
                    group[k] = ((v["on"], v["at"]), n, v)
        open_ = {k: x for k, x in open_.items() if k not in last or x[0] > last[k][0]}
        newer = lambda k: f"; {open_[k][1]} on {_on(open_[k][2]['on'])}, not signed yet" if k in open_ else ""      # noqa: E731
        goal: dict = {}
        for t in sorted(get("targets"), key=lambda t: (t["set_at"], str(t["target_id"]))):
            goal[t["patient_id"], t["eye"]] = (t["mmhg"], t["set_at"])
        def high_now(limit):      # not signed, and above it: named apart
            high: dict = {}
            for (pid, eye), (_, n, v) in sorted(open_.items(), key=lambda x: (str(x[0][0]), x[0][1])):
                if (mm := limit(pid, eye)) is not None and n > mm:
                    high.setdefault(pid, []).append((f"{EYE[eye]} {n} on {_on(v['on'])}, not signed yet" + (f", target {mm}" if a.target else ""), "encounters", v["encounter_id"], None, None))
            if high:
                notes.append("A pressure of a visit that is not signed yet is named, not counted.")
            return high
        star = lambda v: ", note corrected later" if v["corrected"] else ""      # noqa: E731
        if a.target:
            found = {}
            for (pid, eye), (_, n, v) in sorted(last.items(), key=lambda x: (str(x[0][0]), x[0][1])):
                mm, set_at = goal.get((pid, eye), (None, None))
                if mm is not None and n > mm:
                    found.setdefault(pid, []).append((f"{EYE[eye]} {n} on {_on(v['on'])}{star(v)}, target {mm} set {_on(set_at)}{newer((pid, eye))}", "encounters", v["encounter_id"], None, None))
            keep(found, "the last signed pressure above the target on file, in either eye", high_now(lambda p, eye: goal.get((p, eye), (None, None))[0]))
            set_for = {p for (p, _), (g, _at) in goal.items() if g is not None}
            notes.append(f"Only a chart with a target typed in can be here: {_names(set_for, 'chart has', 'charts have')} one. A target that only a note speaks of is not seen.")
        if a.above:
            found = {}
            for (pid, eye), (_, n, v) in sorted(last.items(), key=lambda x: (str(x[0][0]), x[0][1])):
                if n > a.above:
                    found.setdefault(pid, []).append((f"{EYE[eye]} {n} ({_on(v['on'])}{star(v)}){newer((pid, eye))}", "encounters", v["encounter_id"], None, None))
            keep(found, f"the last signed pressure above {a.above}, in either eye", high_now(lambda p, eye: a.above))
    if a.above and a.when:
        rows = [(v, [f"{EYE[e]} {n}" for e, n in (("OD", v["od"]), ("OS", v["os"])) if n is not None and n > a.above]) for v in get("iops", since=since) if v["signed"] and since <= v["on"] <= until]
        rows.sort(key=lambda x: (x[0]["on"], x[0]["at"]), reverse=True)
        found = {}
        for v, high in rows:
            if high:
                found.setdefault(v["patient_id"], []).append((f"{', '.join(high)} ({_on(v['on'])}{', note corrected later' if v['corrected'] else ''})", "encounters", v["encounter_id"], v["on"], None))
        keep(found, f"a signed pressure above {a.above} {_during(since, until, today)}")
        if until == today:
            notes.append("Visits that are not signed yet are not counted.")
    if a.given:
        before = has
        since = since or dt.date.min      # "Who has had an SLT?": ever
        one, more, fits, _ = GIVEN[a.given]
        rows = [t for t in get("treatments", since=since) if t["done_on"] and since <= t["done_on"] <= until and (fits(t["code"]) if t["code"] else re.search(GIVEN[a.given][3], t["name"], re.I)) and (not a.of or t["drug"] and holds(a.of, t["drug"]))]
        elsewhere = [t for t in rows if not t["doctor"] and (before is None or t["patient_id"] in before)]
        rows = sorted((t for t in rows if t["doctor"]), key=lambda t: (t["done_on"], str(t["treatment_id"])), reverse=True)
        keep(by(rows, lambda t: (_treated(t), "treatments", t["treatment_id"], t["done_on"], t["doctor"])), f"{one}{f' of {_called(a.of)}' if a.of else ''} recorded at a signed visit {_during(since, until, today)}")
        if elsewhere:
            notes.append(f"{_names(elsewhere, 'entry', 'entries')} typed in by hand (given elsewhere, or before this program) {'is' if len(elsewhere) == 1 else 'are'} not counted.")
        blank = [t for t in get("treatments", since=since) if a.of and t["done_on"] and since <= t["done_on"] <= until and t["doctor"] and fits(t["code"] or "") and not t["drug"] and t["code"] in treatments.NEEDS_DRUG and (before is None or t["patient_id"] in before)]
        if blank:
            notes.append(f"{_names(blank, 'injection has', 'injections have')} no drug recorded and {'is' if len(blank) == 1 else 'are'} not counted.")
        if (a.of or "").strip().lower() in _OWN:
            notes.append("An entry that names only the substance, and not this product, is not counted.")
        if a.given == "surgery":
            notes.append("Every procedure that is no injection and no laser counts as an operation.")
    if a.seen:
        since = since or dt.date.min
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
        since = since or dt.date.min + dt.timedelta(days=1)      # "no OCT on file": none at all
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
              for p in has if newest.get(p, dt.date.min) < since}, f"no {what} stored, recorded or billed here" + ("" if since < dt.date(2, 1, 1) else f" {_during(since, today, today)}"))
        notes.append("A test done elsewhere, or one that stands only in the words of a note, is not seen by this count.")
    if a.away:
        since = since or span("1 year", today)[0]
        keep({p: [(f"last visit {_on(on)}", None, None, None, None)] for p, on in came.items() if on < since}, f"no visit here {_during(since, today, today)}")
        notes.append("Nobody writes down here who moved away or died.")
    if a.referrals:
        rows = sorted((t for t in get("tasks") if t["kind"] == "referral" and t["status"] == "open" and not t["reported"]), key=lambda t: (t["made"], str(t["task_id"])))
        other: dict = {}      # a report from outside that was filed on the chart and not on the referral: nobody can say whose answer it is
        for t in get("tests", kinds=set()):
            if t["kind"] == "outside_report":
                other[t["patient_id"]] = max(other.get(t["patient_id"], dt.date.min), t["on"])
        line = lambda t: (f"{t['title']}, ordered {_on(t['made'])}" + (f"; a report from outside was filed on {_on(other[t['patient_id']])}" if t["patient_id"] in other and other[t["patient_id"]] >= t["made"] else ""), "tasks", t["task_id"], None, None)      # noqa: E731
        maybe = [t for t in rows if other.get(t["patient_id"], dt.date.min) >= t["made"]]
        keep(by([t for t in rows if t not in maybe], line), "a referral that is open, with no report filed on it", by(maybe, line))
        notes.append("Whether a referral went out, or the patient went there, is not in this count.")
    if a.planned:
        _, more, fits, words = GIVEN[a.planned]
        done = by([t for t in get("treatments") if t["done_on"] and (fits(t["code"]) if t["code"] else re.search(words, t["name"], re.I))], lambda t: t)
        exact = [k for k in GIVEN if k not in ("injection", "laser", "surgery")]
        kind_of = lambda t: {k for k in exact if (GIVEN[k][2](t["code"]) if t.get("code") else re.search(GIVEN[k][3], t.get("name") or t["title"], re.I))}      # noqa: E731
        found, closed = {}, {}
        for t in sorted(get("tasks"), key=lambda t: (t["made"], str(t["task_id"]))):
            if t["kind"] not in ("order", "referral") or t["status"] == "cancelled" or not re.search(words, t["title"], re.I):
                continue
            # The very same procedure on that eye, on a later day, answers the order. Anything else of the kind only may have ("PRP, second session" on the day of the first; an SLT after an order for a YAG).
            left, maybe, sure = [], [], False
            side = t["eye"] if t["eye"] in EYE else _eye_in(t["title"])
            for eye in ("OD", "OS") if side == "OU" else (side,):
                since_then = [d for d in done.get(t["patient_id"], []) if d["done_on"] >= t["made"] and (eye not in ("OD", "OS") or d["eye"] not in ("OD", "OS") or d["eye"] == eye)]
                if any(d["done_on"] > t["made"] and kind_of(d) & kind_of(t) and eye in ("OD", "OS") and d["eye"] in ("OU", eye) for d in since_then) and not _AGAIN.search(t["title"]):
                    continue
                left.append(eye)
                sure |= not since_then
                maybe += [d for d in since_then if d not in maybe]
            if not left:
                continue
            eye = EYE.get("OU" if len(left) == 2 else left[0])
            row = (f"{t['title']}{f' ({eye})' if eye and eye not in t['title'].lower() else ''}, ordered {_on(t['made'])}" + (f"; since then: {'; '.join(_treated(d) for d in maybe)}" if maybe else ""), "tasks", t["task_id"], None, None)
            if t["status"] == "done":
                closed.setdefault(t["patient_id"], []).append((f"{row[0]}; closed" + (f": “{t['resolution']}”" if t["resolution"] else ""), *row[1:]))
            elif not sure or _ABOUT_IT.search(t["title"]):      # "Clearance for cataract surgery": is the operation itself ordered?
                closed.setdefault(t["patient_id"], []).append(row)
            else:
                found.setdefault(t["patient_id"], []).append(row)
        keep(found, f"an open order or referral for {'an' if GIVEN[a.planned][0][0] in 'aeio' else 'a'} {GIVEN[a.planned][0]}, and none recorded here since", closed)
        notes.append("Not seen by this count: a plan that was never made an order, and what was done at a visit that is not signed yet.")
    ahead: dict = {}
    for x in get("ahead"):
        if x["on"] >= today and (x["patient_id"] not in ahead or x["on"] < ahead[x["patient_id"]]["on"]):
            ahead[x["patient_id"]] = x
    if a.unbooked:
        if has is None:                    # "Which patients have no return visit?"
            year = span("1 year", today)[0]
            keep({p: [] for p, on in came.items() if on >= year}, f"a visit here since {_on(year)}")
        keep({p: [] for p in has if p not in ahead}, "no visit booked, today's included")

    # ---------- whose patients, and in which order ----------
    signed: dict = {}
    for v in visits:
        if v["signed"]:
            signed.setdefault(v["patient_id"], []).append(v)
    doctors = {str(d["user_id"]): d["full_name"] for d in get("doctors")}
    mixed = set() if a.count else set(get("mixed"))
    own, others, apart = {}, {}, {}
    for p, x in has.items():
        if a.count:
            by_me = [e for e in x if e[4] is None or e[4] == me]
        else:      # a colleague's newer injection must stand there, too
            by_me = [e if e[4] is None or e[4] == me else (f"{e[0]} ({doctors.get(e[4]) or 'another doctor'})", *e[1:]) for e in x]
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
            notes.append(f"{_names(others, 'more patient', 'more patients')} of other doctors, or without a signed visit here, {'stands' if len(others) == 1 else 'stand'} behind yours.")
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
        if len(text) > 6:      # one of each condition first
            first = [next(e[0] for e in x if e[1] == table) for table in dict.fromkeys(e[1] for e in x)]
            text = [*(first + [t for t in text if t not in first])[:5], f"{len(text) - 5} more"]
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

    keep_free = min(len(apart), CAP // 4)      # whoever is named apart must be seen
    rows = [row(p, own[p]) for p in ordered(own)[:CAP - keep_free]]
    rows += [row(p, others[p], doctors.get(str(next((e[4] for e in others[p] if e[4]), None))) or of(p) or "another doctor") for p in ordered(others)[:CAP - keep_free - len(rows)]]
    rows += [row(p, apart[p], "two people may share this chart" if p in mixed else "not counted, please look") for p in sorted(apart, key=lambda p: (name(p).casefold(), str(p)))[:CAP - len(rows)]]
    if len(rows) < len(ids):
        notes.append(f"Names: {len(rows)} of {len(ids)} are shown.")
    return {"line": line, "how": how, "notes": [n for n in notes if n], "rows": rows}


# ---------- the rows on the server ----------

SIGNED = "e.status IN ('signed', 'billed')"
CAME = f"({SIGNED} OR e.status <> 'cancelled' AND NOT {main.PATIENT_LEFT})"      # the longer half is asked about unsigned visits only
CORRECTED = "EXISTS (SELECT 1 FROM notes n WHERE n.encounter_id = e.encounter_id AND n.kind = 'amendment' AND n.content->'glasses' IS NULL AND n.content->'billing_codes' IS NULL)"
_BOXES = ", ".join(f"f.{b}_{s}" for b in watching.BEHIND for s in ("od", "os"))
# of a joined chart nothing stays behind but list entries that stand word for word on the kept one, too (the hidden chart is not in `patients`: row-level security)
_KEPT = "AND patient_id IN (SELECT patient_id FROM patients)"
SQL = {
    "problems": f"SELECT problem_id, patient_id, code, description FROM problems WHERE status = 'active' {_KEPT} ORDER BY recorded_at, problem_id",
    "meds": f"SELECT med_id, patient_id, name, eye, sig, use_kind, use_words, use_on FROM medications WHERE status = 'active' {_KEPT} ORDER BY recorded_at, med_id",
    "allergies": f"SELECT allergy_id, patient_id, substance, reaction FROM allergies WHERE removed_at IS NULL {_KEPT} ORDER BY recorded_at, allergy_id",
    "iops": f"SELECT e.patient_id, e.encounter_id, e.date_of_service AS on, e.created_at AS at, f.iop_od AS od, f.iop_os AS os, {SIGNED} AS signed, {CORRECTED} AS corrected FROM encounters e JOIN clinical_findings f USING (encounter_id) "
            f"WHERE e.status <> 'cancelled' AND (f.iop_od IS NOT NULL OR f.iop_os IS NOT NULL) AND e.date_of_service >= %(since)s",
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
    # the day of the visit that ordered it, or the last one that ordered it again (main.sign writes that into `detail`)
    "tasks": "SELECT t.task_id, t.patient_id, t.kind, t.title, t.eye, t.status, least(t.created_at::date, e.date_of_service) AS made, t.detail, t.resolution, "
             "EXISTS (SELECT 1 FROM imaging_instances i WHERE i.study_id = t.report_study_id AND i.status = 'stored') AS reported FROM tasks t LEFT JOIN encounters e ON e.encounter_id = t.encounter_id WHERE t.kind IN ('order', 'referral')",
    "ahead": f"SELECT a.patient_id, a.starts_at::date AS on, false AS here, 'appointments' AS table, a.appointment_id AS id FROM appointments a WHERE a.status = 'scheduled' AND a.starts_at::date >= current_date AND NOT EXISTS (SELECT 1 FROM encounters e WHERE {main.SEEN_WITHOUT_DESK}) "
             f"UNION ALL SELECT e.patient_id, e.date_of_service, true, 'encounters', e.encounter_id FROM encounters e WHERE e.date_of_service = current_date AND e.status IN ('queued', 'in-progress') AND NOT {main.LEFT_UNSEEN} ORDER BY 2, 3 DESC, 5",
    "returns": "SELECT recall_id, patient_id, due_on FROM recalls WHERE status = 'due' ORDER BY due_on, recall_id",
    "doctors": "SELECT user_id, full_name FROM users",
    "people": "SELECT patient_id, first_name, last_name, dob FROM patients WHERE patient_id = ANY(%(ids)s)",
}


def ordered_on(made: dt.date, detail: str | None) -> dt.date:
    return max([made, *(dt.date.fromisoformat(x) for x in scan_orders._AGAIN.findall(detail or ""))])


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
            if name == "tasks":
                rows = [{**r, "made": ordered_on(r["made"], r["detail"])} for r in rows]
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
