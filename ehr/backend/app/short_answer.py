"""The answer first: one short line on top of everything a look-up found (look_up.py, field `short`), so that a doctor with a patient in the chair reads "4 injections of aflibercept (Eylea), right eye, Jun 29 to Nov 7, 2026" and not ten entries.
A short line reads more certain than ten entries, so it only COUNTS rows of this record and QUOTES boxes of signed notes whole, with their day and eye. It never says "better", "worked", "safe" or "never had".
A question is understood only when EVERY word of it belongs to a known form (`_only`): one other word ("why", "not", "without", a name) and there is no line, only what the look-up shows anyway. When two things may be meant, both are named.
Words of a note that was corrected later never stand without the correction (`_fixed`). `say` = the same out loud, for the patient's ears too: numbers, eyes and dates, never a finding, a disease, an allergy or a reason; None: "on the screen"."""
from __future__ import annotations

import datetime as dt
import re

from . import cds, kinds, look_up, over_time, pressure, story, told_meds, worked_out
from .look_up import _day, _on

I = re.I
EYE = {"OD": "right eye", "OS": "left eye", "OU": "both eyes", "NA": "eye not recorded", None: "eye not recorded"}
MOST_WORDS = 60          # all lines together; more is no short answer
# words that ask and change nothing about what is asked. "not", "no", "without", "why", "who", "should" are missing on purpose
_ASK = set("a an the and or of in on at to for from with by about is are was were be been being am do does did done has have had can could would i me my we us our you she he they her him them his hers their it its this that these those there here what what's whats which when when's how how's "
           "patient patients patient's pt eye eyes side please tell show see saw seen look looked find found know check chart record records file ever so far now currently still yet already again any all some much many got get gotten getting give gave given go going gone date dates day just actually s".split())
_EVER = re.compile(r"\b(?:ever|always|before|previously|at any time|once)\b", I)      # "was it ever high": the last four numbers would be no answer
SHORT = re.compile(r"(?:what(?:'s| is) )?(?:(?:the|a) )?(?:(?:short|quick|brief|one[- ]minute|thirty[- ]second|30[- ]second) (?:version|summary|overview|rundown|recap|story)|nutshell|gist|bottom line|tl;?dr)(?: (?:of|on|for|about) (?:her|him|them|this patient|the patient|(?:the|this|her|his) (?:chart|record|case|history)))?", I)


def meant(question: str) -> str:
    """The other ways to ask for the whole chart on one page."""
    return "catch me up" if SHORT.fullmatch(story._plain(question)) else question


class _Q:
    """The question in small words: its eye, its stretch of time and "last time" taken out."""

    def __init__(self, question: str, out: dict, today: dt.date):
        t = re.sub(r"[’‘]", "'", " ".join(question.split()))
        for r in out["read_as"]:
            t = re.sub(rf"\b{re.escape(r['said'])}\b", r["as"], t)
        q = look_up.Question(re.sub(r"[?!.]+\s*$", "", t))
        self.whole = q.text.lower()
        t, self.last = re.subn(r"\b(?:(?:at|on|from|during) )?(?:the |her |his |my |our )?last (?:time|visit|exam|appointment)\b", " ", q.text, flags=I)
        q.text = t
        t = look_up._period(q, today)
        self.since, self.until, self.dated = q.since, q.until, q.since is not None or q.until is not None
        self.today = self.dated and q.since == q.until == today
        self.eye = None
        for eye, rx in look_up._EYE:
            if rx.search(t):
                self.eye, t = eye if self.eye is None else "OU", rx.sub(" ", t)
        self.text = " ".join(re.sub(r"[^a-z0-9%/'.+ -]+", " ", t.lower()).split())
        self.both = self.eye == "OU"        # "in both eyes": an eye that has none is named as well
        self.when = _when(self) if self.dated else ""
        self.eyes = [self.eye] if self.eye in ("OD", "OS") else ["OD", "OS"]

    def only(self, topic: str | re.Pattern, extra: str = "") -> re.Match | None:
        """The topic, if every other word is one that asks or stands in `extra`."""
        rx = topic if isinstance(topic, re.Pattern) else re.compile(rf"\b(?:{topic})\b", I)
        if not (m := rx.search(self.text)):
            return None
        rest = re.findall(r"[a-z0-9][a-z0-9'/.+-]*", rx.sub(" ", self.text))
        return m if all(w in _ASK or w in extra.split() for w in rest) else None


def _when(q) -> str:
    """The stretch of time that was asked about, in days."""
    return f"{_on(q.since)} to {_on(q.until)}" if q.since and q.until and q.since != q.until else f"since {_on(q.since)}" if q.until is None else f"until {_on(q.until)}" if q.since is None else _on(q.since)


class _Chart:
    """The record, and which visits the lines speak of."""

    def __init__(self, chart: dict, today: dt.date):
        self.rows, self.today, self.pages = chart, today, kinds._pages(chart)
        self.data = over_time.build(chart, today)
        self.used: list = []                # the visits whose words or numbers stand in the lines

    def boxes(self, label: str, eye: str) -> list[tuple]:
        """What signed exams wrote in this box of this eye, newest first: (day, words, visit)."""
        return [(v["date_of_service"], e.text, v["encounter_id"]) for v, es, _ in self.pages for e in es if e.title == label and e.eye == eye]

    def note(self, events: list[dict]) -> None:
        """The notes of the days on which these treatments were given: a correction there may be about the eye or the drug."""
        days = {e["on"] for e in events}
        self.used += [t.get("encounter_id") for t in self.rows["treatments"] if not t.get("removed_at") and str(t["done_on"]) in days]

    def said(self) -> set[str]:
        return {str(v) for v in self.used if v}

    def whole(self, label: str, page) -> str | None:
        return next((e.text for e in page[1] if e.title == label), None)


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:]


def _span(a: dt.date, b: dt.date) -> str:
    return _on(a) if a == b else f"{_on(a).rsplit(',', 1)[0] if a.year == b.year else _on(a)} to {_on(b)}"


def _days(days: list[dt.date]) -> str:
    """"Nov 4 and Dec 26, 2026"."""
    said = [_on(d) for d in days]
    if len({d.year for d in days}) == 1:
        said = [*(s.rsplit(",", 1)[0] for s in said[:-1]), said[-1]]
    return said[0] if len(said) == 1 else ", ".join(said[:-1]) + " and " + said[-1]


def _words(lines) -> int:
    return sum(len(x.split()) for x in lines)


def _fixed(c: _Chart, lines: list[str]) -> list[str] | None:
    """The corrections of the notes that were quoted, whole, right below; None: too long to stand here, so no short answer."""
    more = [f"That note ({_on(v['date_of_service'])}) was corrected on {_on(f['on'])}: “{' '.join(f['text'].split())}”" for v, _, fixes in c.pages if str(v["encounter_id"]) in c.said() for f in fixes]
    return None if len(more) > 2 or _words(more) > 45 else [*lines, *more]


# ---------- treatments: how many, which eye, when, how long ago ----------

_KIND = [("shot", r"(?:(?:eye|intravitreal) )?(?:injections?|shots?|injs?)|inject(?:ed|ing)?"), ("slt", r"slts?"), ("lpi", r"lpis?|iridotom(?:y|ies)"), ("yag", r"yag(?: (?:laser|capsulotomy))?|capsulotomy"), ("prp", r"prp"), ("laser", r"lasers?(?: treatments?)?|lasered"),
         ("cataract", r"cataract (?:surgery|operation|extraction)"), ("vit", r"vitrectomy|ppv"), ("trab", r"trabeculectomy|trab"), ("operation", r"(?:eye )?(?:surger(?:y|ies)|operations?)")]
_GIVEN = "number total count treatments treatment times time first last latest most recent recently receive received before until past far long ago since passed weeks week days months month years year today's next perform performed"
_INTO = {"aflibercept", "bevacizumab", "ranibizumab", "faricimab", "brolucizumab", "pegcetacoplan", "avacincaptad pegol", "triamcinolone"}
_LASERS = ("slt", "lpi", "yag", "prp", "laser")


_NAMES = [(n, re.compile(rf"\b{re.escape(n)}\b", I)) for n in sorted(cds.NAMES, key=lambda n: (-len(n), n)) if len(n) > 3]


def _drug(text: str) -> str | None:
    """The one drug that is named."""
    found = [n for n, rx in _NAMES if n.split()[0].lower() in text.lower() and rx.search(text)]
    return found[0] if found and all(n in found[0] for n in found[1:]) else None


def _events(c: _Chart, kind: str, drug: str | None, eye: str) -> tuple[list[dict], list[dict]]:
    """The treatments that were meant, oldest first, and what may have been one as well."""
    out, maybe = [], []
    for events, other in worked_out._events(worked_out.Asked("around", kind=kind, drug=drug), c.data[eye]):
        out, maybe = out + [e for e in events if not e["lasts"]], maybe + [m for m in other if m.get("lasts") is not True]
    return out, maybe


_DONE = re.compile(r"\b(?:injected|given|gave|administered|performed|received|underwent|got|had)\b", I)
_RETOLD = re.compile(r"\b(?:s/p|status[- ]post|after|following|since|h/o|hx|history of|had|underwent|elsewhere|previous|prior|post[- ]?op\w*)\b", I)
_AHEAD = re.compile(r"\b(?:will|return|plan\w*|schedul\w*|next|consider\w*|if|declin\w*|refus\w*|defer\w*|discuss\w*|recommend\w*|not|no|never|hold|may|should|would|could|risks?|consent)\b", I)
# what an exam or a note says about an eye that was treated, by the kind of treatment
_SIGNS = {"cataract": r"\b(?:PC|AC|SC)?[- ]?IOLs?\b|\bPCIOL|\bpseudophak|\baphaki|\bartificial lens|\bintraocular lens|cataract (?:surgery|extraction)|\bphaco\b", "yag": r"\byag\b|capsulotomy|\bopen capsule", "lpi": r"\bLPIs?\b|\bPIs?\b|iridotom", "prp": r"\bPRP\b|panretinal|laser scars?|photocoag",
          "slt": r"\bSLT\b|\bALT\b|trabeculoplasty", "vit": r"vitrectom|\bPPV\b", "trab": r"trabeculectom|\btrab\b|\bbleb\b", "other": r"\bLASIK\b|\bPRK\b|\bbuckle\b|\btube shunt|\bAhmed\b|\bBaerveldt\b|\biStent\b|\bMIGS\b|\bPKP?\b|\bDSA?EK\b|\bDMEK\b|corneal (?:graft|transplant)|blepharoplasty|retinal detachment repair|strabismus surgery"}
_UNDER = {"operation": ("cataract", "vit", "trab", "other"), "laser": ("yag", "lpi", "prp", "slt")}


def _elsewhere(c: _Chart, eyes: list[str], kind: str, drug: str | None) -> bool:
    """Does a signed note speak of such a treatment that is not on the list? Then a count of the list is no answer."""
    want = cds.read(drug).ingredients if drug else None
    shots = kind == "shot" or drug and bool(want & _INTO)
    days = {str(t["done_on"]) for t in c.rows["treatments"]}
    for v, es, fixes in c.pages:
        for e in (*es, *(look_up.Entry("Correction", x["text"], v["date_of_service"]) for x in fixes)):
            for part in re.split(r"(?<=[.;,])\s+", e.text):
                named = [eye for eye, rx in look_up._EYE if rx.search(part)] or ([e.eye] if e.eye in ("OD", "OS") else [])
                mine = ["OD", "OS"] if not named or "OU" in named else named
                if shots and str(v["date_of_service"]) not in days and _DONE.search(part) and not _AHEAD.search(part) and (re.search(r"\binject|\bshots?\b|intravitreal", part, I) or any(rx.search(part) and cds.read(n).ingredients & _INTO for n, rx in _NAMES)):
                    return True
                for k in _UNDER.get(kind, (kind,)):
                    if k in _SIGNS and re.search(_SIGNS[k], part, I if k not in ("lpi",) else 0) and (e.title in _EXAM or _RETOLD.search(part) or _DONE.search(part)) and not _AHEAD.search(part):
                        has = [eye for eye in mine if k != "other" and any(worked_out._events(worked_out.Asked("around", kind=k), c.data[eye])[0][0])]
                        if [eye for eye in (mine if named else []) if eye in eyes and eye not in has] or not named and not has:
                            return True
    return False


_EXAM = {label for _, label in look_up.letters.EXAM}


def _named(name: str) -> str:
    return re.sub(r"^Intravitreal injection: ", "", name) if ": " in name else "drug not recorded" if name.startswith("Intravitreal injection") else name


def _told(eye: str, events: list[dict], shots: bool) -> str:
    """One line for one eye: everything that was counted, by name."""
    days, by = [dt.date.fromisoformat(e["on"]) for e in events], {}
    for e in events:
        by.setdefault(e["name"], []).append(dt.date.fromisoformat(e["on"]))
    n, first = len(events), next(iter(by))
    if shots:
        what = f"{n} injection{'' if n == 1 else 's'}"
        if len(by) == 1:
            return f"{what}{', ' if _named(first) == 'drug not recorded' else ' of '}{_named(first)}, {EYE[eye]}, {_span(days[0], days[-1])}."
        return f"{what}, {EYE[eye]}, {_span(days[0], days[-1])}: {', '.join(f'{len(d)} {_named(k)}' for k, d in by.items())}."
    return " ".join(f"{_cap(k)}, {EYE[eye]}, {_on(d[0]) if len(d) == 1 else f'{len(d)} times: {_days(d)}'}." for k, d in by.items())


def _ago(on: dt.date, today: dt.date) -> tuple[str, list[str]]:
    """In words, and out loud: only what is exact ("3 weeks" for 27 days is not)."""
    n = (today - on).days
    if n < 14:
        return f"{n} day{'' if n == 1 else 's'}", [f"n{n}", "day_ago" if n == 1 else "days_ago"]
    weeks, rest = divmod(n, 7)
    return f"{weeks} weeks" + (f" and {rest} day{'' if rest == 1 else 's'}" if rest else ""), [f"n{weeks}", "weeks_ago"] if not rest and n <= 182 else []


def _which(q: _Q) -> tuple[str, str | None, str] | None:
    """(kind, drug, the words that name it)."""
    if d := _drug(q.text):
        return "drug", d, rf"{re.escape(d)}(?: (?:injections?|shots?|treatments?))?"
    k = next((x for x in _KIND if re.search(rf"\b(?:{x[1]})\b", q.text, I)), None)
    return (k[0], None, k[1]) if k else None


def _treatments(q: _Q, c: _Chart, out: dict):
    if not (w := _which(q)) or q.today or not q.only(w[2], _GIVEN):
        return None
    kind, drug, _ = w
    long = re.search(r"\bhow long\b|\b(?:days|weeks|months) since\b|\bhow many (?:days|weeks|months|years)\b", q.text)
    if long and not re.search(r"\b(?:since|ago)\b", q.text) or re.search(r"\b(?:next|before|until)\b", q.text) and not re.search(r"\bbefore$", q.text):
        return None                          # "how long did the injection last", "when is the next one"
    if re.search(r"\b(?:how many|any|more)\b.*\bleft$|^(?:injections?|shots?|treatments?|lasers?) left$", q.whole):
        return None                          # "how many injections are left": the left eye, or still to come?
    per, unsure, all_ = {}, [], 0
    for eye in ("OD", "OS"):
        events, maybe = _events(c, kind, drug, eye)
        all_ += len(events) + len(maybe)
        inside = lambda e: (q.since is None or e["on"] >= str(q.since)) and (q.until is None or e["on"] <= str(q.until))      # noqa: E731
        per[eye] = [e for e in events if inside(e)]
        unsure += [(eye, m) for m in maybe if eye in q.eyes and inside(m) and not any(m == x for _, x in unsure)]
    if not all_:
        return _none_given(q, c, out, kind, drug)
    if len(unsure) > 2 or _elsewhere(c, q.eyes, kind, drug):
        return None
    here = [e for e in q.eyes if per[e]]
    of_time = f", {q.when}," if q.dated else ""
    lines, say = [], []
    if not here:
        lines.append(f"None{of_time} on the list of treatments{f' for the {EYE[q.eye]}' if q.eye in ('OD', 'OS') else ''}.")
        lines += [_told(e, per[e], kind == "shot" or worked_out._NAMES["shot"] in per[e][0]["name"].lower()) for e in ("OD", "OS") if per[e] and e not in q.eyes]
    for eye in here:
        events, shots = per[eye], all("intravitreal" in e["name"].lower() for e in per[eye])
        last, one = dt.date.fromisoformat(events[-1]["on"]), re.search(r"\b(?:last|latest|most recent|first)\b", q.text)
        c.note(events)
        k = 0 if re.search(r"\bfirst\b", q.text) else -1
        newest = max((t["on"] for t in c.data[eye]["given"] if re.search("intravitreal", t["name"], I)), default=None)
        later = [t for t in c.data[eye]["given"] if re.search("intravitreal", t["name"], I) and not t["no_eye"] and t["on"] > events[-1]["on"]] if shots and drug else []
        if one and not long:
            on = dt.date.fromisoformat(events[k]["on"])
            lines.append(f"{'First' if k == 0 else 'Last'}{' injection' if shots else ''}{f' of {_named(events[k]["name"])}' if shots and drug else ''}: {EYE[eye]}, {'' if shots and drug else _named(events[k]['name']) + ', '}{_on(on)} ({_ago(on, c.today)[0]} ago){f'. {len(events)} {f"in the time asked about ({q.when})" if q.dated else "in all"}' if len(events) > 1 or q.dated else ''}.")
            say += [eye, "last_injection", f"d:{on}"] if shots and k and str(on) == newest else [eye, "laser", f"d:{on}"] if kind in _LASERS else ["on_screen"]
        elif long:
            on = dt.date.fromisoformat(events[k]["on"])
            text, clips = _ago(on, c.today)
            if re.search(r"\bdays\b", q.text) and (n := (c.today - on).days) >= 14:
                text, clips = f"{n} days", [f"n{n}", "days_ago"] if n <= 100 else []
            lines.append(f"{text} since the {'first' if k == 0 else 'last'} {'injection' if shots else 'one'}{f' of {_named(events[k]["name"])}' if shots and drug else ''}: {EYE[eye]}{'' if shots and drug else ', ' + _named(events[k]['name'])}, {_on(on)}.")
            say += [eye, "last_injection", f"d:{on}", *clips] if shots and k and str(on) == newest else [eye, "laser", f"d:{on}", *clips] if kind in _LASERS else ["on_screen"]
        else:
            lines.append(f"{_cap(q.when)}: {_told(eye, events, shots)}" if q.dated else _told(eye, events, shots))
            if shots and events[-1]["on"] != newest:
                say += ["on_screen"]
            elif shots:
                say += [f"n{len(events)}", "injection" if len(events) == 1 else "injections", eye, "last_injection", f"d:{last}"]
            else:
                say += [x for e in events for x in (eye, "laser", f"d:{e['on']}")] if kind in _LASERS and len(events) < 3 else ["on_screen"]
        if later and not q.dated and not any(m["on"] == later[-1]["on"] for _, m in unsure):
            lines.append(f"The last injection of any drug, {EYE[eye]}: {_named(worked_out._name(later[-1]))}, {_on(dt.date.fromisoformat(later[-1]['on']))}.")
    if q.both and len(here) == 1:
        lines.append(f"None on the list of treatments for the {EYE['OS' if here == ['OD'] else 'OD']}.")
    lines += [f"Also on file: {_named(m['name'])}{'' if 'eye not recorded' in m['name'] else ', ' + EYE[e]}, {_on(dt.date.fromisoformat(m['on']))}." for e, m in unsure]
    return lines, None if unsure or "on_screen" in say or not here or q.both or q.dated else say


_IMPLANT = re.compile(r"\b(?:PC|AC|SC)?[- ]?IOLs?\b|\bPCIOL|\bpseudophak|\bimplant|\bartificial lens|\bintraocular lens", I)


def _none_given(q: _Q, c: _Chart, out: dict, kind: str, drug: str | None):
    """None on the list of treatments. It may still stand in words: then only they are shown."""
    if kind == "cataract":
        lines, used = [], []
        for eye in q.eyes:
            seen = list(reversed(c.boxes("Lens", eye)))
            k = next((k for k, (_, text, _v) in enumerate(seen) if _IMPLANT.search(text) and not re.search(r"\b(?:no|not|without|never)\b", text, I)), None)
            if k is None:
                continue
            before = f"“{seen[k - 1][1]}” {_on(seen[k - 1][0])}, then " if k else ""
            lines.append(f"Lens, {EYE[eye]}: {before}“{seen[k][1]}” {_on(seen[k][0])}{'' if k else ', the first exam here'}.")
            used += [x[2] for x in seen[max(0, k - 1):k + 1]]
        c.used += used
        return (["No cataract surgery is on the list of treatments here.", *lines], None) if lines else None
    if out["chart"] or out["visits"] or not out["missing"] or q.dated:
        return None
    shots = [_told(e, x, True) for e in ("OD", "OS") if (x := _events(c, "shot", None, e)[0])]
    return ([f"No entry holds {_or(out['missing'])}.", *(f"On file: {x}" for x in shots)] if kind == "shot" or drug and cds.read(drug).ingredients & _INTO else [f"No entry holds {_or(out['missing'])}."]), None


def _or(words: list[str]) -> str:
    return " or ".join(f"“{w}”" for w in words)


def _interval(q: _Q, c: _Chart, out: dict):
    """"Can we extend the interval?": the days between the injections, nothing about whether."""
    drug = _drug(q.text)
    if q.dated or not q.only(r"(?:injection |treatment )?intervals?|(?:far|long) apart|(?:time|days|weeks) between|how often", f"injections injection shots shot extend lengthen shorten stretch current treatments last {drug or ''}") or not drug and not re.search(r"inject|shots?|interval|treat", q.text) or _elsewhere(c, q.eyes, "shot", None):
        return None
    lines = []
    for eye in q.eyes:
        shots = [t for t in c.data[eye]["given"] if re.search("intravitreal", t["name"], I) and not t["no_eye"]]
        if len(shots) < 2:
            continue
        if drug and any(not cds.read(drug).ingredients <= cds.read(t["drug"] or "").ingredients for t in shots) or any(t["no_eye"] and t["on"] >= shots[0]["on"] and re.search("intravitreal", t["name"], I) for t in c.data[eye]["given"]):
            return None                      # two drugs in turn, or an injection whose eye nobody wrote down
        c.note(shots)
        gaps = [t["days"] for t in shots[1:]]
        if None in gaps:
            return None                      # something in between may have been an injection as well
        last = dt.date.fromisoformat(shots[-1]["on"])
        lines.append(f"Days between the injections, {EYE[eye]}: {'the last 5 ' if len(gaps) > 5 else ''}{', '.join(map(str, gaps[-5:]))}. {(c.today - last).days} days since the last, {_on(last)}.")
    return (lines, None) if lines else None


# ---------- numbers ----------

_PRESSURE, _VISION = r"(?:eye |intraocular )?pressures?|iops?|tensions?", r"visions?|(?:visual )?acuity|va|eyesight"
_TREND = "up down high higher low lower rise rising risen trend trends trending over time last latest recent recently history numbers readings change changed changes changing stable steady improve improving improved better worse doing run running good why drop dropping dropped increase increased increasing decrease decreasing"


def _values(c: _Chart, eye: str, key: str, n: int = 4, since: str = "") -> list[dict]:
    return [v for v in c.data[eye]["visits"] if v[key] not in (None, "") and v["on"] >= since][-n:]


def _numbers(c: _Chart, eyes: list[str], iop: bool, n: int = 4):
    """The last measured signed visits of these eyes in one line, oldest first."""
    vis = lambda e: [v for v in c.data[e]["visits"] if any(v[k] not in (None, "") for k in (("iop",) if iop else ("va_cc", "va_sc")))][-n:]      # noqa: E731
    days = sorted({v["on"] for e in eyes for v in vis(e)})[-n:]
    if not days:
        return None
    rows = {e: {v["on"]: v for v in vis(e)} for e in eyes}
    key = "iop" if iop else "va_cc" if any(r["va_cc"] for x in rows.values() for r in x.values()) else "va_sc"
    if not iop and any(not r[key] for x in rows.values() for r in x.values()):
        return None                          # one visit with, one without correction: never one row of numbers
    if any(len(c.data[e]["visits"]) != len({v["on"] for v in c.data[e]["visits"]}) for e in eyes):
        return None                          # two signed visits on one day
    c.used += [v["visit"] for x in rows.values() for v in x.values() if v["on"] in days]
    name = "Pressure" if iop else f"Vision {'with' if key == 'va_cc' else 'without'} correction"
    a, b = dt.date.fromisoformat(days[0]), dt.date.fromisoformat(days[-1])
    told = "; ".join(f"{EYE[e]} {', '.join(str(rows[e][d][key]) if d in rows[e] else 'not measured' for d in days)}" for e in eyes)
    line = f"{name}, {f'last {len(days)} measured visits ({_span(a, b)})' if len(days) > 1 else _on(a)}: {told}."
    clean = all(re.fullmatch(r"\d{1,2}", str(rows[e][d][key])) if d in rows[e] else False for e in eyes for d in days)
    return line, ["pressure", "last_visits", *(x for e in eyes for x in (e, *(f"n{rows[e][d][key]}" for d in days)))] if iop and clean else None


def _trend(q: _Q, c: _Chart, out: dict):
    iop = q.only(_PRESSURE, _TREND + " controlled")
    if not iop and not q.only(_VISION, _TREND) or q.dated and not q.today or re.search(r"\bwhen\b", q.text) or _EVER.search(q.text):
        return None
    if re.search(r"\bwhy\b", q.text) and not re.search(r"\b(?:up|high|higher|down|low|lower|worse)\b", q.text):
        return None
    eyes = ["OD", "OS"] if re.search(r"\b(?:higher|lower|better|worse)\b", q.text) else q.eyes      # "is it higher in the left eye": than in the right one
    if not (told := _numbers(c, eyes, bool(iop), 1 if q.last else 4)):
        return None
    newest = c.pages[0][0]["date_of_service"]
    if q.last and _on(newest) not in told[0]:
        return [f"At the last signed visit, {_on(newest)}, none was written.", told[0]], None, "iop" if iop else "va"
    return [told[0]], told[1], "iop" if iop else "va"


def _since_then(q: _Q, c: _Chart, out: dict):
    """The numbers around a treatment: "how is he doing on Eylea", "did the SLT work", "how bad was it before the first shot". Counted by worked_out.py; what they mean is the doctor's."""
    if q.dated:
        return None
    if re.search(r"\bbefore\b", q.text) and (w := _which(q)) and q.only(w[2], "bad good before first last started treatment treatments worse"):
        said = {"shot": "injection"}.get(w[0], w[1] or w[0])
        text = f"vision before the {'last' if re.search(r'last', q.text) else 'first'} {said}"
        return _blocks(q, c, worked_out.work_out(text, q.eye, None, None, c.rows, c.today), True)
    m = re.search(r"\b(?:doing|responding|respond|responded|response)\b.*\b(?:on|to|with|since|after)\b|\b(?:did|does|is|has|are|do)\b.*\b(?:work|works|working|worked|help|helps|helping|helped)\b|\btrend\b.*\bsince\b|\bsince\b", q.text)
    if not m or not (w := _which(q)):
        return None
    trend = re.search(rf"\b(?:{_PRESSURE}|{_VISION})\b", q.text, I)
    if not q.only(rf"{w[2]}|{_PRESSURE}|{_VISION}", "doing responding respond responded response work works working worked help helps helping helped trend since after started start first treatment treatments well over time changed change"):
        return None
    kind, drug, _w = w
    lines, used, also = [], False, []
    for eye in q.eyes:
        events, maybe = _events(c, kind, drug, eye)
        if maybe:
            return None
        if not events:
            continue
        shots, first = all("intravitreal" in e["name"].lower() for e in events), events[0]["on"]
        iop = bool(re.search(rf"\b(?:{_PRESSURE})\b", trend[0], I)) if trend else not shots
        if not iop and not shots or iop and shots and not trend or len(events) > 1 and not shots:
            return None                      # what a cataract operation was for, or which laser of two, nobody can tell from here
        of = f"{EYE[eye]}, {_told(eye, events, shots).split(f', {EYE[eye]}')[0]}, {_span(dt.date.fromisoformat(first), dt.date.fromisoformat(events[-1]['on']))}"
        key = "iop" if iop else "va_cc"
        if not iop and any(not v["va_cc"] and v["va_sc"] for v in c.data[eye]["visits"] if v["on"] >= first):
            return None
        rows = [v for v in c.data[eye]["visits"] if v[key]]
        before, after = [v for v in rows if v["on"] < first][-1:], [v for v in rows if v["on"] >= first]
        if not after:
            return None
        c.note(events)
        c.used += [v["visit"] for v in (*before, *after[-5:])]
        many = f"{'pressure' if iop else 'vision'}{f' before {before[0][key]},' if before else ''} from that day on {f'(last 5 of {len(after)}) ' if len(after) > 5 else ''}{', '.join(str(v[key]) for v in after[-5:])}"
        lines.append(f"{_cap(of)}: {many}.")
        also += [x for x in worked_out._else(c.data[eye], {**events[0], "until": None}, None) if _named(events[0]["name"]) not in x and x not in also]
        used = True
    if not used or q.both and len(lines) < 2:
        return None
    return [*lines, *_also(also)], None, "iop" if iop else "va"


def _also(others: list[str]) -> list[str]:
    """What else changed in that time: a number never stands there as if one treatment alone had made it."""
    if not others:
        return []
    line = f"Also since then: {'; '.join(re.sub('^Intravitreal injection: ', '', x) for x in others)}."
    return [line if len(line.split()) <= 25 else f"{len(others)} other changes of treatment since then stand below."]


def _label(line: str) -> str:
    """"Before: 19" -> "before 19"; "Highest after that day: 18" keeps its colon."""
    return re.sub(r"^([A-Z][A-Za-z ]*)(:| at )", lambda m: m[1].lower() + (m[2] if m[2] != ":" or " " in m[1] and m[1] != "That day" else ""), line)


def _blocks(q: _Q, c: _Chart, worked: dict | None, early: bool = False):
    """What worked_out.py counted, whole: the numbers before, that day and after, and those that have no place in an order ("soft"). Too long for here: no line."""
    if not worked or worked["star"] or q.both and len(worked["eyes"]) < 2:
        return None                          # a number of a corrected note: with its star below
    lines, peak = [], re.search(r"\b(?:highest|lowest|best|worst|max|maximum|min|minimum|peak|how high|how low)\b", q.text)
    for e in worked["eyes"]:
        for b in e["blocks"]:
            mine, also = [x for x in dict.fromkeys(b["lines"]) if not x.startswith("Also ")], [x for x in b["lines"] if x.startswith("Also ")]
            if any(x.startswith(("Not counted", "When it was begun")) for x in mine):
                return None
            if peak:
                mine = [x for x in mine if re.match(rf"(?:{'|'.join(worked_out._WORDS.values())}|Without a number|Not measured)", x)]
                word = next((w for w in ("highest", "lowest", "best", "worst") if w[:3] in peak[0].lower()), "highest" if peak[0].lower() in ("peak", "max", "maximum") else "lowest")
                mine = [x for x in mine if not re.match("|".join(worked_out._WORDS.values()), x) or x.lower().startswith(word)]
                if mine and re.match("Pressure|Vision", b["title"]) and not any(x.startswith("Without") for x in mine):      # "soft" has no place in an order: named, never left out
                    m = worked["of"]
                    seen = [v for v in c.data[e["eye"]]["visits"] if (q.since is None or v["on"] >= str(q.since)) and (q.until is None or v["on"] <= str(q.until))]
                    mine += [worked_out._no_number(odd)] if (odd := worked_out._odd(worked_out._values(seen, m), m)) else []
            elif early:
                mine = [x for x in mine if x.startswith(("Before", "That day", "Without a number"))]
            if mine and all("not measured" in x for x in mine):
                return None
            if mine:
                title = re.sub(r"^Intravitreal injection: |^(?:Pressure|Vision) of the signed visits$", "", b["title"]).replace("of that time", q.when)
                title = re.sub("^(Pressure|Vision)", lambda m: m[1].lower(), title)
                lines.append(f"{_cap(EYE[e['eye']])}{', ' + title if title else ''}: {'; '.join(_label(x) for x in mine)}.".replace(" of that time", ""))
                if also and not early:
                    lines += [x for x in _also([x for x in also[0].split(": ", 1)[1].split("; ") if b["title"].split(",")[0].split(": ")[-1] not in x]) if x not in lines]
    return (lines, None, worked["of"] if worked["of"] and not early and (q.until is None or q.until >= c.today) else None) if 0 < len(lines) <= 5 and _words(lines) <= MOST_WORDS else None


def _worked(q: _Q, c: _Chart, out: dict):
    if not out.get("worked") or q.today:
        return None
    form = "apart" if any(re.match(r"\d+ injections?\b|No injection", b["title"]) for e in out["worked"]["eyes"] for b in e["blocks"]) else ""
    return None if form or re.search(r"\b(?:and|between)\b", q.text) else _blocks(q, c, out["worked"], bool(re.search(r"\b(?:before|prior|pre)\b", q.text)))


# ---------- the boxes of the exam ----------

_BOX = [(r"optic (?:nerves?|discs?|disks?)|nerves?|discs?|disks?|cups?|cupping|cup(?:s)?[- /](?:to[- ])?(?:disc|disk)(?: ratios?)?|c/?d(?: ratios?)?", ["Optic nerve"]), (r"maculas?|maculae", ["Macula"]), (r"corneas?", ["Cornea"]),
        (r"(?:cataract|lens|lenses|implant|iol|pseudophakic|phakic|cataracts|implants|iols)(?: status)?", ["Lens"]), (r"anterior chambers?|chambers?", ["Anterior chamber"]), (r"iris(?:es)?", ["Iris"]), (r"(?:eye)?lids?", ["Lids"]), (r"conjunctivas?", ["Conjunctiva"]),
        (r"(?:retinal )?(?:periphery|peripheries)", ["Periphery"]), (r"(?:retinal )?vessels", ["Vessels"]), (r"vitreous", ["Vitreous"]), (r"pupils?", ["Pupils"]), (r"retinas?|fundus|fundi|back", ["Macula", "Vessels", "Periphery", "Vitreous"])]
_ALL_TIMES = r"\b(?:over time|history|trend|compare|compared|changed?|changes|changing|progress\w*|worse|better|stable|ratios?|visits|years|times)\b"
_LOOKS = "look looks looked looking like appear last latest exam exams examination findings finding over time times history trend compare compared ratio ratios change changed changes changing progressing progressed progression stable worse better normal clear flat dry wet healthy ok okay put kind type status written visit visits doing recent bad years dense mature grade"


def _box(q: _Q, c: _Chart, out: dict):
    if q.dated or not c.pages or _EVER.search(q.text):
        return None
    m = next((labels for rx, labels in _BOX if q.only(rx, _LOOKS)), None)
    if not m or re.search(r"\bwhen\b", q.text) or m == ["Lens"] and re.search(r"\bhow many\b", q.text):
        return None
    newest, lines, rows = c.pages[0][0]["date_of_service"], [], []
    for label in m:
        have = {e: c.boxes(label, e) for e in q.eyes}
        if not any(have.values()):
            continue
        one = {e: h[0] for e, h in have.items() if h}
        c.used += [x[2] for x in one.values()]
        said = "; ".join(f"{EYE[e]} “{one[e][1]}”{f' ({_on(one[e][0])})' if len({x[0] for x in one.values()}) > 1 else ''}" if e in one else f"{EYE[e]}: nothing written" for e in q.eyes)
        lines.append(f"{label}{f', {_on(next(iter(one.values()))[0])}' if len({x[0] for x in one.values()}) == 1 else ''}: {said}.")
        if q.last and any(x[0] != newest for x in one.values()):
            lines.append(f"At the last visit, {_on(newest)}, nothing was written there{'' if all(x[0] != newest for x in one.values()) else ' for the ' + next(EYE[e] for e, x in one.items() if x[0] != newest)}.")
        if re.search(_ALL_TIMES, q.whole) and len(m) == 1 and not q.last:
            fixed = {v["encounter_id"]: [f"{_on(f['on'])}: “{f['text']}”" for f in fixes] for v, _, fixes in c.pages}
            by: dict = {}
            for e, h in have.items():
                for on, text, vid in h:
                    by.setdefault((on, vid), []).append((e, text))
            rows = [{"on": str(on), "eye": e, "text": text, "corrected": " ".join(fixed.get(vid, []))} for (on, vid), x in sorted(by.items(), key=lambda x: (x[0][0], str(x[0][1])), reverse=True) for e, text in x][:24]
    if len(m) > 1 and (bare := [x.lower() for x in m if not any(c.boxes(x, e) for e in q.eyes)]) and lines:
        lines.append(f"Nothing is written for the {', '.join(bare)}.")
    return (lines, None, None, {"title": m[0], "rows": rows} if len({r["on"] for r in rows}) > 1 else None) if lines else None


_FIND = [("fluid", r"(?:(?:retinal|macular) )?fluid", r"(?:(?:sub|intra)-?retinal )?fluid|SRF|IRF"), ("hemorrhage", r"ha?emorrhages?|bleed(?:ing)?|blood", r"ha?emorrhag(?:es?|ic)|heme|blood|bleed(?:ing)?"), ("edema", r"(?:macular |corneal )?(?:edema|swelling)|cme|dme", r"o?edema(?:tous)?|CME|DME|swelling|swollen"),
         ("cells", r"cells?", r"cells?"), ("flare", r"flare", r"flare"), ("ulcer", r"(?:corneal )?ulcer", r"ulcers?"), ("infiltrate", r"infiltrates?", r"infiltrates?"), ("staining", r"stain(?:ing)?", r"stain(?:ing|s)?"), ("dendrite", r"dendrites?", r"dendrites?")]
_ANY = "|".join(f[2] for f in _FIND)
# words that may stand beside a finding and leave it what it is; any other word ("healed", "vessels", "possible", "minus") and nobody can tell
_BESIDE = r"trace|tr|rare|few|some|mild|moderate|severe|small|large|tiny|dense|scattered|persistent|residual|recurrent|cystoid|macular|corneal|retinal|sub-?retinal|intra-?retinal|foveal|subfoveal|central|paracentral|peripheral|superior|inferior|nasal|temporal|dot|blot|flame|punctate|epithelial|stromal|active|new|increased|decreased|improved|improving|stable|unchanged|less|more|right|left|eye|and|or|with|of|the|in|at|on|od|os|ou|[1-4]\+|[1-9]|x|mm|oct|exam|drusen|exudates?|ped"
_THERE = re.compile(rf"(?:(?:{_BESIDE}|{_ANY})(?:\s+|/|$))+", I)
_GONE = re.compile(rf"(?:(?:no|without)\s+(?:(?:{_BESIDE}|{_ANY})(?:\s+|/|$))+|(?:(?:{_BESIDE}|{_ANY})\s+)+(?:resolved|gone|absent))", I)
_DOUBT = re.compile(r"\b(?:no|not|non|without|w/o|resolv\w*|gone|den(?:y|ies|ied)|negative|absent|free|never|neg|possible|possibly|probable|suspect\w*|question\w*|if|rule|ruled|r/o|risk|watch|versus|vs|history|hx|prior|previous\w*|old|less|clear\w*)\b|\?", I)
_KIN = re.compile(r"\b(?:mothers?|fathers?|moms?|dads?|parents?|family|brothers?|sisters?|siblings?|aunts?|uncles?|grand\w+|sons?|daughters?|cousins?|relatives?|wife|husband|twin|fhx?|maternal|paternal)\b", I)


def _holds(rx: re.Pattern, text: str) -> bool | None:
    """Does this text say that the finding is there? None: nobody can tell."""
    found = False
    for sentence in re.split(r"[.;\n]+(?=\s|$)", text):
        absent = False
        for part in re.split(r",|\bbut\b|\s(?=(?:no|without)\s)", sentence):
            part = part.strip()
            if not rx.search(part):
                absent = absent or bool(re.match(r"(?:no|without)\b", part, I))
                continue
            if _GONE.fullmatch(part):
                absent = True
            elif absent or not _THERE.fullmatch(part):
                return None
            else:
                found = True
    return found


def _finding(q: _Q, c: _Chart, out: dict):
    """"When did the fluid go away?": when the exams wrote it last, and what the next one wrote. Any other word about it later on, and nothing is said."""
    f = next((f for f in _FIND if q.only(f[1], "macula retina cornea retinal macular corneal go went away gone disappear disappeared resolve resolved clear cleared last first start started begin began appear appeared written noted left same worse better")), None)
    if not f or q.dated or not c.pages:
        return None
    name, _, words = f
    rx = re.compile(rf"\b(?:{words})\b", I)
    has = lambda text: _holds(rx, text)      # noqa: E731
    place = {"Macula"} if re.search(r"\b(?:macul\w*|cme|dme)\b", q.text) else {"Cornea"} if re.search(r"\b(?:cornea\w*|ulcer|infiltrates?|stain\w*|dendrites?)\b", q.text) else {"Macula", "Vessels", "Periphery"} if re.search(r"\bretinal?\b", q.text) else {"Anterior chamber"} if name == "flare" else None
    exam = {label for _, label in look_up.letters.EXAM}
    elsewhere = [(e.on, has(e.text)) for v, es, fixes in c.pages for e in (*es, *(look_up.Entry("Correction", x["text"], v["date_of_service"]) for x in fixes)) if e.title not in exam] + [(e.on, has(e.text)) for e in look_up._of_chart(c.rows, c.today) if not e.title.startswith("Problem")]
    first, lines = bool(re.search(r"\b(?:first|start\w*|beg[ai]n|appear\w*)\b", q.text)), []
    for eye in q.eyes:
        for label in sorted(exam & place if place else exam):
            seen = list(reversed(c.boxes(label, eye)))
            told = [has(text) for _, text, _v in seen]
            if None in told:
                return None
            if True not in told:
                continue
            k = told.index(True) if first else len(told) - 1 - told[::-1].index(True)
            on, text, vid = seen[k]
            if any(h is not False and on_ and (on_ < on if first else on_ > on) for on_, h in elsewhere):
                return None
            if not first and any(v["date_of_service"] > seen[-1][0] and e.title not in _EXAM and re.search(r"\b(?:macul|cornea|retina|chamber|AMD|DME|CRVO|BRVO)", e.text, I) or v["date_of_service"] > on and e.title in ("Assessment", "Correction") and re.search(r"\b(?:active|again|recur\w*|reactivat\w*|leak\w*|worse\w*)\b", e.text, I) for v, es, _ in c.pages for e in es):
                return None                  # something later is written about it, in words of its own
            then = seen[k + 1] if not first and k + 1 < len(seen) else None
            newest = seen[-1] if then and seen[-1] is not then and seen[-1][1] != then[1] else None      # it may have come back under another word
            c.used += [vid, *([then[2]] if then else []), *([newest[2]] if newest else [])]
            lines.append(f"{_cap(name)}, {label.lower()}, {EYE[eye]}: {'first' if first else 'last'} written {_on(on)} (“{text}”)." + ("" if first else f" Next exam, {_on(then[0])}: “{then[1]}”.{f' The newest, {_on(newest[0])}: “{newest[1]}”.' if newest else ''}" if then else " No later exam of it."))
    return (lines, None) if 0 < len(lines) <= 3 and not (q.both and len(lines) < 2) else None


_PLAIN = re.compile(r"(?:(?:normal|clear|quiet|deep|white|flat|attached|round|reactive|and|equal|healthy|within|limits|full|intact|pink|sharp|formed|wnl|nl|no|apd|[,./ ])+)", I)


def _eye(q: _Q, c: _Chart, out: dict):
    """"Is the left eye still good?", "how is he doing": the last numbers and the macula of each eye. No opinion."""
    if q.dated or not c.pages or not q.only(re.compile(r"\Z"), "about good bad worse better stable doing look looks looking like last ok okay fine describe everything anything well") or q.eye is None and not re.search(r"\b(?:worse|better|stable|doing)\b", q.text):
        return None
    if re.search(r"\b(?:when|which|many|everything|any|anything)\b", q.text) or _EVER.search(q.text):
        return None
    if re.search(r"\b(?:worse|better|stable|doing)\b", q.text):
        told = [_numbers(c, q.eyes, False), _numbers(c, q.eyes, True)]
        if any(x is None and any(v[k] for e in q.eyes for v in c.data[e]["visits"] for k in keys) for x, keys in zip(told, (("va_cc", "va_sc"), ("iop",)))):
            return None                      # it was measured, and has no place in one row: a line about the rest alone would hide it
        told = [x for x in told if x]
        return ([x[0] for x in told], None, "both") if told else None
    lines = []
    for eye in q.eyes:
        parts = []
        for name, keys in (("vision", ("va_cc", "va_sc")), ("pressure", ("iop",))):
            v = next((v for v in reversed(c.data[eye]["visits"]) if any(v[k] for k in keys)), None)
            for k in keys if v else ():
                if v[k]:
                    parts.append((v["on"], f"{name} {v[k]}{dict(va_cc=' with correction', va_sc=' without correction').get(k, '')}", v["visit"]))
        exams = [(label, *c.boxes(label, eye)[:1]) for label in ("Macula", *sorted(_EXAM - {"Macula"}))]
        newest = max((x[1][0] for x in exams if len(x) > 1), default=None)
        parts += [(str(x[1][0]), f"{x[0].lower()} “{x[1][1]}”", x[1][2]) for x in exams if len(x) > 1 and (x[0] == "Macula" or x[1][0] == newest and not _PLAIN.fullmatch(x[1][1].strip()))]
        if parts:
            c.used += [p[2] for p in parts]
            same = len({p[0] for p in parts}) == 1
            lines.append(f"{_cap(EYE[eye])}{f', {_on(dt.date.fromisoformat(parts[0][0]))}' if same else ''}: {', '.join(p[1] + ('' if same else f' ({_on(dt.date.fromisoformat(p[0]))})') for p in parts)}.")
    return (lines, None, "both") if lines and _words(lines) <= MOST_WORDS else None


# ---------- medicines, diseases ----------

def _line(m: dict, days: dict) -> str:
    since, off = days.get(m.get("encounter_id")) or _day(m["recorded_at"]), None
    eye = f", {EYE[m['eye']]}" if m["eye"] in ("OD", "OS", "OU") else ""
    if m["status"] == "active":
        old = m.get("source") == "old system"
        return f"On the list now: {m['name']}{eye}{', ' + m['sig'] if m['sig'] else ''}, {'brought from the old system' if old else 'since'} {_on(since)}.{' ' + told_meds.used(m) + '.' if m.get('use_kind') else ''}"
    off = days.get(m.get("stopped_encounter")) or _day(m["stopped_at"])
    return f"{_cap(m['name'])}{eye}, {'changed' if m.get('replaced_by') else 'stopped'}{f' {_on(off)}' if off else ''}{': “' + m['stopped_reason'] + '”' if m.get('stopped_reason') else ', no reason written'}."


def _medicine(q: _Q, c: _Chart, out: dict):
    """What the list says of a medicine; and behind it what the patient said about it at a visit and nobody has checked yet."""
    got, asked = _listed(q, c, out), list(told_meds.MED.finditer(q.text))
    told = [f"Said on {_on(day)}, not checked yet: “{words}”." for day, words in told_meds.unchecked(c.rows["tasks"]) if any(told_meds.one_name(m["n"]) & told_meds.one_name(words) for m in asked)]
    if not told or len(told) > 3:
        return got if not told else None
    if got:
        return [*got[0], *told], got[1]
    held = any(told_meds.one_name(m["n"]) & told_meds.one_name(x["name"]) for m in asked for x in c.rows["medications"] if not x.get("mistake"))
    alone = q.only("|".join(re.escape(m["name"]) for m in asked), "on taking take takes using use uses drop drops medicine medication meds drug still really actually any a the")
    return (["Not on the medication list.", *told], None) if alone and not held and not q.dated and re.search(r"\b(?:on|tak(?:e|es|ing)|us(?:e|es|ing))\b", q.text) else None


def _listed(q: _Q, c: _Chart, out: dict):
    """One drug that is named: every line of it. Or a kind of drug ("a blood thinner"): what the list holds of it."""
    days = {v["encounter_id"]: v["date_of_service"] for v in c.rows["encounters"]}
    known = "taking take takes using use uses used drop drops start started stop stopped quit off why dose strength how often long since medicine medication list tried try before first prescribe prescribed reason tolerate come came discontinue discontinued"
    lines_of = lambda ms: [_line(m, days) for m in sorted(ms, key=lambda m: (m["status"] != "active", -(_day(m.get("stopped_at")) or days.get(m.get("encounter_id")) or _day(m["recorded_at"])).toordinal(), m["name"], str(m["eye"])))]      # noqa: E731
    mine = [m for m in c.rows["medications"] if not m.get("mistake")]
    if (d := _drug(q.text)) and not q.dated and q.only(re.escape(d), known):
        want, brand = cds.read(d).ingredients, set()
        ms = [m for m in mine if want <= cds.read(m["name"]).ingredients and (q.eye not in ("OD", "OS") or m["eye"] in (q.eye, "OU", "NA", None))]
        if not ms or len(ms) > 3 or any(_events(c, "drug", d, e)[0] for e in ("OD", "OS")):
            return None
        for v, es, fixes in c.pages:         # the newest plan may stop what still stands on the list
            for e in (*es, *(look_up.Entry("Correction", x["text"], v["date_of_service"]) for x in fixes)):
                for part in re.split(r"(?<=[.;,])\s+", e.text):
                    if e.title in ("Assessment", "Plan", "Correction") and re.search(r"\b(?:stop|stopped|discontinu\w*|d/c|hold|switch\w*|replac\w*|change\w*|instead|off|quit)\b", part, I) and any(rx.search(part) and cds.read(n).ingredients & want for n, rx in _NAMES):
                        if any(m["status"] == "active" and (days.get(m.get("encounter_id")) or _day(m["recorded_at"])) <= v["date_of_service"] for m in ms):
                            return None
        lines = lines_of(ms)
        if re.search(r"\b(?:long|start\w*|since|first|began|begin)\b", q.text) and (over := [m for m in ms if m["status"] != "active"]):
            starts = [(m, days.get(m.get("encounter_id")) or _day(m["recorded_at"])) for m in over]
            lines += [f"{_cap(m['name'])} came on the list {_on(on)}{', brought from the old system' if m.get('source') == 'old system' else ''}." for m, on in sorted(starts, key=lambda x: x[1])]
        return lines, None
    # "which drops made him red": the reason that was written when it came off
    if (m := q.only(r"red|redness|itch(?:y|ing)?|burn(?:s|ed|ing)?|sting(?:s|ing)?|irritat(?:ed?|ing|ion)", "drop drops medicine medication meds drug drugs make made makes making cause caused causes bother bothered")) and re.search(r"\b(?:which|what)\b", q.text) and not q.dated:
        rx = re.compile(rf"\b{re.match(r'red|itch|burn|sting|irritat', m[0], I)[0]}", I)
        ms = [x for x in mine if x["status"] != "active" and rx.search(x.get("stopped_reason") or "")]
        allergic = [f"Allergy: {a['substance']} (“{a['reaction']}”)." for a in c.rows["allergies"] if rx.search(a.get("reaction") or "")]
        return ([*lines_of(ms), *allergic], None) if ms and len(ms) + len(allergic) <= 3 else None
    named = [w for w in out["looked_for"] if "allerg" not in w.lower()]
    if q.dated or len(named) != 1 or out["missing"] or out["more"]["chart"] or out.get("kind") or out.get("worked") or out.get("may"):
        return None
    word = named[0].lower()
    if word in q.text and q.only(re.escape(word), "on taking take takes using use uses drop drops medicine medication meds drug") and re.search(r"\b(?:on|tak(?:e|es|ing)|us(?:e|es|ing))\b", q.text):
        rows = [r for r in out["chart"] if r["title"].startswith("Medication list") and r["marks"]]
        if rows and len(rows) <= 3:
            return [f"{r['title']}: {r['text']}." for r in rows], None
    if word in q.text and q.only(re.escape(word), "allergic allergy allergies reaction reactions react reacts reacted") and "allerg" in q.text:
        rows = [r for r in out["chart"] if r["title"] == "Allergy" and any(a < len(re.split(r"[:.]", r["text"])[0]) for a, _ in r["marks"])]      # the substance itself, not the "hives" behind it
        return ([f"Allergy, {r['text']}." for r in rows], None) if rows and len(rows) <= 3 else None
    if word in q.text and q.only(re.escape(word), "a history problem problems list known diagnosed disease") and not re.search(r"\bon\b", q.text):
        rows = sorted((r for r in out["chart"] if r["title"].startswith("Problem list")), key=lambda r: "over" in r["title"])
        if rows and len(rows) <= 3 and (not out["visits"] or any(not r["other"] for r in rows)):
            return [f"{r['title']}: {r['text']}." for r in rows], None
    return None


def _may(q: _Q, c: _Chart, out: dict):
    """Before a prescription only what speaks AGAINST it stands on top: a silent check never reads as a yes."""
    if not (may := out.get("may")):
        return None
    if not may["kinds"]:
        stops = [(r["title"], [w["text"] for w in r["warnings"] if w["level"] == "stop"]) for r in may["rows"]]
        lines = [f"Label warning, {x}." if x.lower().startswith(t.lower()) else f"Label warning, {t}: {x}." for t, xs in stops for x in xs]
        return (lines, None) if 0 < len(lines) <= 3 else None
    if not re.search(r"\b(?:tried|try|failed|had|used|been on)\b", q.text):
        return None
    had = [x for r in may["rows"] for x in r["had"]]
    had.sort(key=lambda x: (not x.startswith("On the list now"), x.startswith("On the list before") is False))
    return ([_cap(x) + "." for x in had], None) if 0 < len(had) <= 5 else None


# ---------- what is ahead, what was said ----------

_THING = [("an injection", r"injections?|shots?|inject"), ("an OCT", r"octs?"), ("a visual field", r"(?:visual )?fields?(?: tests?)?|hvfs?|vfs?|(?:24|30|10)-2"), ("an operation", r"(?:cataract )?(?:surger(?:y|ies)|operations?)"), ("a laser", r"lasers?|slt|yag|lpi")]
_COMING = "next upcoming future coming appointment appointments visit visits booking bookings booked scheduled schedule follow follow-up followup up return returning back come due need needs should will must supposed to be seen ahead set recall recalls"


def _ahead(q: _Q, c: _Chart, out: dict):
    if (out.get("kind") or {}).get("key") != "ahead":
        return None
    thing = next((x for x in _THING if re.search(rf"\b(?:{x[1]})\b", q.text, I)), None)
    if not q.only(re.compile(thing[1] if thing else r"\Z", I), _COMING) or q.eye and not thing:
        return None
    drugs = lambda text: thing[0] == "an injection" and any(rx.search(text) and cds.read(n).ingredients & _INTO for n, rx in _NAMES)      # noqa: E731  # "Eylea OS" is one as well
    names = lambda text: not thing or bool(re.search(rf"\b(?:{thing[1]})\b", text, I)) or drugs(text)      # noqa: E731
    booked = sorted((_day(a["starts_at"]), a["reason"] or "") for a in c.rows["appointments"] if a["status"] == "scheduled" and _day(a["starts_at"]) >= c.today)
    due = sorted(r["due_on"] for r in c.rows["recalls"] if r["status"] == "due" and (names(r["reason"] or "") or not booked))
    lines = [f"Booked: {_on(booked[0][0])}{': ' + booked[0][1] if booked[0][1] else ''}{f', and {len(booked) - 1} more' if len(booked) > 1 else ''}."] if booked else ["No booking ahead."]
    if thing and booked:                     # "the next injection": only a booking that says so is one
        mine = [b for b in booked if names(b[1])]
        eyes = [{e for e, rx in look_up._EYE if rx.search(b[1])} for b in mine]
        if any(re.search(r"\b(?:no|not|without|cancel\w*|declin\w*|refus\w*|after|instead|if|or|vs|possible|maybe)\b|\?", b[1], I) for b in mine) or q.eye in ("OD", "OS") and any(not e for e in eyes):
            return None                      # "no injection, pressure check"
        mine = [b for b, e in zip(mine, eyes) if q.eye not in ("OD", "OS") or e & {q.eye, "OU"}]
        if not mine and q.eye in ("OD", "OS"):
            return None
        lines = [f"Booked: {_on(mine[0][0])}: {mine[0][1]}.{f' {len(mine) - 1} more after that: {_days([b[0] for b in mine[1:4]])}{" and later" if len(mine) > 4 else ""}.' if len(mine) > 1 else ''}"] if mine else [lines[0], f"No booking ahead names {thing[0]}."]
    if due and len(due) <= 4:
        lines[0] += f" Return visit{'s' if len(due) > 1 else ''} due and not booked: {_days(due)}."
    if c.pages and (said := c.whole("Next visit", c.pages[0])) and len(said.split()) <= 25:
        c.used.append(c.pages[0][0]["encounter_id"])
        lines.append(f"Written {_on(c.pages[0][0]['date_of_service'])}: “{said}”.")
    return lines, None


def _call(q: _Q, c: _Chart, out: dict):
    k = out.get("kind") or {}
    if k.get("key") != "calls" or not k["rows"]:
        return None
    r, n = k["rows"][0], len(k["rows"])
    if sum(x["on"] == r["on"] for x in k["rows"]) > 1 or len(r["text"].split()) > 40:
        return None
    waiting = [_day(x["taken_at"]) for x in c.rows["calls"] if x.get("state") in ("waiting", "callback") and str(_day(x["taken_at"])) != r["on"]]
    return [f"{r['title']}, {_on(dt.date.fromisoformat(r['on']))}{f' (the newest of {n})' if n > 1 else ''}: {r['text']}.", *([f"Still open as well: {len(waiting)} earlier, of {_days(sorted(waiting)[-3:])}."] if waiting else [])], None


def _missed(q: _Q, c: _Chart, out: dict):
    if (out.get("kind") or {}).get("key") != "keeping" or q.dated or not re.search(r"\b(?:appointments?|visits?|no[- ]?shows?|show up|cancel\w*|bookings?)\b", q.text):
        return None
    by = {s: sorted(_day(a["starts_at"]) for a in c.rows["appointments"] if a["status"] == s) for s in ("no-show", "left", "cancelled")}
    said = [f"{len(d)} {name}{'s' if len(d) > 1 and name.endswith('ment') else ''} ({_days(d) if len(d) <= 4 else f'the last {_on(d[-1])}'})" for (s, d), name in zip(by.items(), ("missed appointment", "left without being seen", "cancelled appointment")) if d]
    over = sorted(_day(a["starts_at"]) for a in c.rows["appointments"] if a["status"] == "scheduled" and _day(a["starts_at"]) < c.today)
    return [f"On file: {', '.join(said)}." if said else "No booking here is marked as missed or cancelled.", *([f"{len(over)} past booking{'' if len(over) == 1 else 's'} without an outcome: {_days(over[-3:])}."] if over else [])], None


def _open(q: _Q, c: _Chart, out: dict):
    s = out.get("story") or {}
    if not s.get("only_open") or not s["open"]:
        return None
    names = [("visit not signed", "visits not signed", r"Not signed"), ("call", "calls", r"Phone call|Reason of a booking"), ("return visit not booked", "return visits not booked", r"Return visit, not booked"), ("booking", "bookings", r"Booked:|Was booked"), ("scan or report", "scans or reports", r".*: (?:not read yet|its pictures changed since it was read|no picture stored|read, and all its pictures were taken off since)$")]
    left, said = list(s["open"]), []
    for one, more, rx in names:
        mine = [x for x in left if re.match(rx, x)]
        left = [x for x in left if x not in mine]
        said += [f"{len(mine)} {one if len(mine) == 1 else more}"] if mine else []
    said += [f"{len(left)} order{'' if len(left) == 1 else 's'} or task{'' if len(left) == 1 else 's'}"] if left else []
    return [f"{len(s['open'])} open: {', '.join(said)}."], None


def _said(q: _Q, c: _Chart, out: dict):
    """"What was my plan?", "show me the last note", "two visits ago": whole boxes of one signed note."""
    if not c.pages:
        return None
    ago = re.search(r"\b(one|two|three|four|2|3|4) visits (?:ago|back)\b", q.text)
    if ago:
        n = {"one": 1, "two": 2, "three": 3, "four": 4}.get(ago[1]) or int(ago[1])
        if n > len(c.pages) or not q.only(r"(?:one|two|three|four|2|3|4) visits (?:ago|back)", "different happened say said write wrote note plan assessment found happen"):
            return None
        page = c.pages[n - 1]
    elif q.dated or q.eye in ("OD", "OS") or out.get("kind") and out["kind"]["key"] != "planned":
        return None
    elif (out.get("last") or {}).get("asked") == 1 or q.last and q.only(re.compile(r"\Z"), "say said write wrote happened happen different last") and re.search(r"\b(?:say|said|write|wrote|happen(?:ed)?)\b", q.text) or q.only(r"plans?|assessments?|impressions?", "say said write wrote last latest note previous"):
        page = c.pages[0]
    else:
        return None
    if len({p[0]["date_of_service"] for p in c.pages[:c.pages.index(page) + 2]}) < min(len(c.pages), c.pages.index(page) + 2):
        return None                          # two visits signed on one day: which one is "the last"?
    want = ("Plan",) if re.search(r"\bplans?\b", q.text) and not re.search(r"\bassess|\bimpression", q.text) else ("Assessment",) if re.search(r"\b(?:assessments?|impressions?)\b", q.text) else ("Assessment", "Plan")
    day, lines = _on(page[0]["date_of_service"]), []
    for label in want:
        if text := c.whole(label, page):
            lines.append(f"{label} of {day}: “{text}”.")
    if not lines or _words(lines) > MOST_WORDS:
        return None
    c.used.append(page[0]["encounter_id"])
    return lines, None


def _began(q: _Q, c: _Chart, out: dict):
    """"When did the wet AMD start?": the first signed note that names it. When it began nobody here knows."""
    if q.dated or q.eye in ("OD", "OS") or len(out["looked_for"]) != 1 or out["missing"] or out["more"]["visits"] or out.get("kind") or out.get("worked") or not out["visits"] or _which(q):
        return None
    word = out["looked_for"][0].lower()
    if word not in q.text or not q.only(re.escape(word), "start started begin began first diagnosed diagnose diagnosis develop developed appear appeared notice noticed long") or not re.search(r"\b(?:when|how long)\b", q.text):
        return None
    of = sorted(((v["on"], [x for x in v["lines"] if x["marks"]], v) for v in out["visits"]), key=lambda x: x[0])
    on, rows, v = of[0]
    beside = lambda x: " ".join(s for s in re.split(r"(?<=[.;])\s+", x["text"]) if any(x["text"][a:b] in s for a, b in x["marks"]))      # noqa: E731  # the sentences that name it
    if not any(x["title"].startswith(("Assessment", "Diagnosis")) for x in rows) or any(_DOUBT.search(beside(x)) or _KIN.search(x["text"]) for x in rows) or any(r["on"] and r["on"] < on for r in out["chart"]) or v["corrections"]:
        return None
    oldest = c.pages[-1][0]["date_of_service"]
    if str(oldest) == on:
        return [f"The first signed visit here, {_on(oldest)}, already names it. When it began is not in this record."], None
    return [f"First written at a signed visit here on {_on(dt.date.fromisoformat(on))}. The visits before it, back to {_on(oldest)}, do not name it."], None


def _code(q: _Q, c: _Chart, out: dict):
    words = [w for w in out["looked_for"] if w.lower() not in ("code", "codes", "diagnosis", "icd", "icd-10", "icd10", "dx", "10")]
    if q.dated or len(words) != 1 or not re.search(r"\b(?:codes?|icd\S*)\b", q.text) or words[0].lower() not in q.text or not q.only(re.escape(words[0].lower()), "code codes diagnosis icd icd-10 icd10 10 dx last used use bill billed"):
        return None
    for v in sorted(out["visits"], key=lambda v: v["on"], reverse=True):
        if rows := [x["text"] for x in v["lines"] if x["title"].startswith("Diagnosis") and x["marks"] and not x["other"] and re.search(r"\([A-Z]\d", x["text"])]:
            c.used += [p[0]["encounter_id"] for p in c.pages if str(p[0]["encounter_id"]) == v["encounter_id"]]
            return [f"Signed {_on(dt.date.fromisoformat(v['on']))}: {x}." for x in rows[:3]], None
    return None


def _scan(q: _Q, c: _Chart, out: dict):
    """The scans that are stored here: how many, the last one, read or not."""
    m = next((x for x in ((r"(?:oct|octs)(?: scans?)? (?:of )?(?:the |her |his )?(?:optic )?(?:nerves?|discs?|disc)|(?:optic )?nerve octs?|rnfl", ("oct_nerve",)), (r"(?:oct|octs)(?: scans?)? (?:of )?(?:the |her |his )?maculas?|macular? octs?", ("oct_macula",)), (r"octs?(?: scans?)?", ("oct_macula", "oct_nerve")),
                           (r"(?:visual )?fields?(?: tests?)?|hvfs?|vfs?", ("visual_field",)), (r"(?:fundus |retinal )?(?:photos?|pictures?)", ("fundus_photo",))) if q.only(x[0], "last latest first most recent compare taken take scan scans two number stored previous")), None)
    if not m or q.dated:
        return None
    by: dict = {}
    for s in c.rows["imaging"]:
        if s["kind"] in m[1] and not s.get("no_images_left"):
            on = _day(s.get("study_local") or s.get("study_at")) or next((v["date_of_service"] for v in c.rows["encounters"] if v["encounter_id"] == s.get("encounter_id")), None) or _day(s["created_at"])
            by.setdefault((s["kind"], s.get("eye")), []).append((on, bool(s.get("interpretation")) and not s.get("read_outdated_at")))
    by = {k: sorted(x) for k, x in by.items() if q.eye not in ("OD", "OS") or k[1] in (q.eye, "OU", "NA", None)}
    if not by or len(by) > 3:
        return None
    test, newest = {"oct_macula": r"\bOCT\b", "oct_nerve": r"\bOCT\b|\bRNFL\b", "visual_field": r"\bH?VFs?\b|visual fields?|\b(?:24|30|10)-2\b", "fundus_photo": r"\bphotos?\b"}[m[1][0]], max(x[-1][0] for x in by.values())
    if any(v["date_of_service"] > newest and e.title not in ("Plan", "Next visit", "Visual fields", "Diagnosis") and re.search(test, e.text, I) for v, es, _ in c.pages for e in es):
        return None                          # a later note speaks of one that is not stored here
    lines = [f"{look_up.KINDS[k]}, {EYE[e]}: {_days([d for d, _ in x]) if len(x) <= 3 else f'{len(x)} stored, the last {_on(x[-1][0])}'}{', the last one read' if x[-1][1] else ', the last one not read yet' if len(x) > 1 and any(r for _, r in x) else ', not read yet'}." for (k, e), x in sorted(by.items(), key=lambda x: (x[0][0], str(x[0][1])))]
    one = next(iter(by.items()))
    return lines, [one[0][1], f"d:{one[1][-1][0]}"] if len(by) == 1 and one[0][1] in ("OD", "OS") and len(one[1]) == 1 else None


def _target(q: _Q, c: _Chart, out: dict):
    if q.dated or not q.only(r"(?:target|goal)(?: pressures?| iops?)?|(?:pressure|iop) (?:target|goal)", "set"):
        return None
    newest = {}
    for t in c.rows.get("targets") or []:
        newest.setdefault(t["eye"], t)
    now = {e: newest[e] for e in q.eyes if e in newest and newest[e]["mmhg"]}
    # a signed note may say another one: then nobody can tell which holds
    since = min((_day(newest[e]["set_at"]) if e in newest else dt.date.min for e in q.eyes), default=dt.date.min)
    if any(e.title in ("Assessment", "Plan") and v["date_of_service"] >= since and pressure.said(e.text) or False for v, es, _ in c.pages for e in es) or any(pressure.said(f["text"]) for _, _, fixes in c.pages for f in fixes if f["on"] >= since):
        return None
    if not now:
        return ["No target pressure is entered for " + ("either eye" if len(q.eyes) == 2 else f"the {EYE[q.eyes[0]]}") + "."], None
    return [f"Target pressure: {'; '.join(f'{EYE[e]} {now[e]['mmhg']} (entered {_on(_day(now[e]['set_at']))})' if e in now else f'{EYE[e]} none entered' for e in q.eyes)}."], None


def _today(q: _Q, c: _Chart, out: dict):
    """What was measured today stands on the page itself; it fills this in."""
    return ([], None, "both") if q.today and q.only(r"technicians?|techs?|workup|work-up", "find found measure measured write wrote numbers today") else None


_NO_TOPIC = {*_ASK, *_TREND.split(), *_GIVEN.split(), *_LOOKS.split(), *"wrong matter away cause caused causing need needs needed thick thin help helps helping helped because due too enough bad really work works working worked safe unread unsigned pending outstanding overdue results result recalls recall reports report scans scan sees gets spikes spike only chance noticed diagnosed severe severity pill pills drop drops medicine medicines medication medications shot shots injection injections".split()}      # "No entry holds “high”" tells nobody anything


_OFFICE = set("insurance insurer approve approved approval authorization authorized copay cost price pharmacy smoke smoker smoking".split())      # words that no entry holds under a medical name


def _nothing(q: _Q, c: _Chart, out: dict):
    """Words that stand nowhere. The page keeps everything else open below: "torn" is in no entry, "tear" may be."""
    missing = [w for w in out["missing"] if w.lower() not in _NO_TOPIC]
    if not missing or q.today or out["count"] or any(out.get(k) for k in ("kind", "worked", "story", "last")) or not re.match(r"(?:what|when|where|which|who|how|is|are|was|were|did|does|do|has|have|any|last|latest)\b", q.whole) or re.search(r"\b(?:should|shall|must)\b", q.whole):
        return None
    if any(re.search(rf"\b(?:{f[1]})\b", q.text, I) for f in _FIND) and q.last or any(_KIN.search(w) for w in missing) and any(_KIN.search(x) for x in _texts(c)):
        return None                          # "blood" may stand there as "hemorrhage", a mother as "family history"
    if len(missing) < len(out["looked_for"]) and not all(_KIN.search(w) or w.lower() in _OFFICE for w in missing):
        return None                          # "asthma or glaucoma", "heart failure": a part stands there, and a "no" on top would read as the answer
    since, until = out["period"] or (None, None)
    if since or until:
        q.since, q.until = (dt.date.fromisoformat(d) if d else None for d in (since, until))
        return [f"No entry of the time asked about ({_when(q)}) holds {_or(missing)}."], None
    return [f"No entry holds {_or(missing)}."], None


def _texts(c: _Chart) -> list[str]:
    return [e.text for _, es, _ in c.pages for e in es] + [f["text"] for _, _, fixes in c.pages for f in fixes] + [e.text for e in look_up._of_chart(c.rows, c.today)]


def _page(q: _Q, c: _Chart, out: dict):
    """The whole chart on one page begins with at most five lines: allergies, problems, treatments, eye medicines, the last numbers. Whatever does not fit is counted, never left out in silence."""
    s = out.get("story")
    if not s or s.get("only_open") or not c.pages:
        return None
    lines, rows, eyes = [], c.rows, [s["only"]] if s.get("only") else ["OD", "OS"]
    few = lambda xs, n=4: ", ".join(xs[:n]) + (f" and {len(xs) - n} more" if len(xs) > n else "")      # noqa: E731
    allergies = [f"{a['substance']}{' (' + a['reaction'] + ')' if a['reaction'] else ''}" for a in sorted(rows["allergies"], key=lambda a: a["substance"].lower())]
    known = ((rows.get("asked") or {}).get("allergies") or {}).get("known_none")
    lines.append(f"Allergies: {few(allergies, 6)}." if allergies else "No known allergies, checked with the patient." if known else "No allergies recorded. That is not the same as none.")
    fits = lambda e: e in eyes or e in ("OU", "NA", None)      # noqa: E731
    problems = [f"{p['description']}{'' if p['eye'] not in EYE or p['eye'] in (None, 'NA') or EYE[p['eye']] in p['description'].lower() or 'bilateral' in p['description'].lower() else ', ' + EYE[p['eye']]}" for p in sorted(rows["problems"], key=lambda p: (p["eye"] in ("NA", None), p["description"] or "")) if p["status"] == "active" and fits(p["eye"])]
    lines.append(f"Problems: {'; '.join(problems[:4])}{f'; and {len(problems) - 4} more' if len(problems) > 4 else ''}." if problems else "The problem list is empty.")
    given = [(eye, name, [t for t in c.data[eye]["given"] if (t["name"], t["drug"]) == name]) for eye in eyes for name in dict.fromkeys((t["name"], t["drug"]) for t in c.data[eye]["given"])]
    if given:
        lines.append("Treatments: " + "; ".join([f"{(n[1] or n[0]) if re.search('intravitreal', n[0], I) else n[0]}, {EYE[e] if not ts[0]['no_eye'] else 'eye not recorded'}, {f'{len(ts)} times, the last ' if len(ts) > 1 else ''}{_on(dt.date.fromisoformat(ts[-1]['on']))}" for e, n, ts in given][:4]) + (f"; and {len(given) - 4} more" if len(given) > 4 else "") + ".")
    drops = sorted({f"{m['name']} ({EYE[m['eye']]})" for m in rows["medications"] if m["status"] == "active" and not m.get("mistake") and m["eye"] in ("OD", "OS", "OU") and fits(m["eye"])})
    others = sum(m["status"] == "active" and not m.get("mistake") and m["eye"] not in ("OD", "OS", "OU") for m in rows["medications"])
    lines.append(f"Eye medicines: {few(drops)}{f'. {others} other medicine' + ('s' if others > 1 else '') + ' on the list' if others else ''}." if drops else f"No eye medicine on the list{f', {others} other' + (' medicines' if others > 1 else ' medicine') if others else ''}.")
    v = c.pages[0]
    c.used.append(v[0]["encounter_id"])
    for _, _, ts in given[:4]:
        c.note(ts)
    said = [f"{EYE[e]} {', '.join(x)}" for e in eyes if (x := [f"{n} {t.text}" for n, label in (("vision", "Vision with correction"), ("vision without correction", "Vision without correction"), ("pressure", "Eye pressure")) for t in v[1] if t.title == label and t.eye == e])]
    lines.append(f"Last signed visit, {_on(v[0]['date_of_service'])}: {'; '.join(said) or 'no vision or pressure written'}.")
    return lines, None, "both"


FAMILIES = (_page, _may, _open, _today, _said, _ahead, _call, _missed, _target, _scan, _interval, _code, _finding, _since_then, _treatments, _medicine, _worked, _trend, _box, _began, _eye, _nothing)


_OF_THE_LAST_VISIT = (_page, _open, _said, _trend, _box, _missed, _nothing)


_NUMBERS = (_trend, _box, _eye, _worked, _since_then, _finding)
_TOPICS = [(re.compile(a, I), re.compile(b, I)) for a, b in ((r"^pressure|, pressure|pressure (?:before|\d)|(?:high|low)est", r"\b(?:iop|pressures?|tension|mmhg)\b"), (r"\b(?:vision|best|worst)\b", r"\b(?:vision|acuity|va|20/\d+|HM|CF|NLP)\b"), (r"“", r"\b(?:macul\w*|cornea\w*|retina\w*|lens|optic|disc|nerve|cup\w*|vitreous|iris|chamber|cells?|flare|fluid|SRF|IRF|CME|cysts?|edema|ha?emorrhages?|ulcer|stain\w*|drusen|exam)\b"))]


def _about(text: str, lines: list[str]) -> bool:
    """May this correction be about what the lines tell? In doubt it is: one that names none of the three topics ("wrong eye")."""
    said = [t for t in _TOPICS if t[1].search(text)]
    return not said or any(t[0].search(x) for t in said for x in lines)


def answer(question: str, chart: dict, today: dt.date, out: dict) -> dict | None:
    """{"lines": the answer, "say": clips or None, "today": which of today's own numbers the page adds (iop | va | both), of which "eye", "first": they come first, "over": {"title", "rows"}: one box over the visits, "open": what was found stays open below it}, or None: only what was found."""
    if out.get("dropped") or out.get("who") or out.get("beside") and not out.get("since"):
        return None                          # a limit nobody applied; the card of the patient begins with a line of its own, and so does the exam beside today's
    if re.search(r"^(?:is there |are there |do we have )?(?:any|how much|how many)\b.*\bleft\W*$|^(?:is|are|was|were) (?:the |her |his |my |that |this )?\w+(?: \w+)? right\W*$|(?:, | (?:that|this|it|all|is|am i|i'm) )right\W*$", question, I):
        return None                          # "she is on Eliquis, right?" is no eye
    q, c = _Q(question, out, today), _Chart(chart, today)
    for family in (_may,) if out.get("may") else (_since_then,) if out.get("since") else FAMILIES:
        c.used = []
        if q.last and family not in _OF_THE_LAST_VISIT:
            continue                         # "last visit" was taken out of the question: only these read it
        if not (found := family(q, c, out)):
            continue
        lines, say, now, over = (*found, None, None)[:4]
        if family in _NUMBERS and not q.last:      # a correction elsewhere may hold a newer number or finding than the boxes
            c.used += [v["encounter_id"] for v, _, fixes in c.pages if any(family is _eye or _about(f["text"], lines) for f in fixes)]
        page, plain = family is _page, lines
        if (lines := _fixed(c, plain)) is None and page:
            days = sorted({v["date_of_service"] for v, _, f in c.pages if f and str(v["encounter_id"]) in c.said()})
            lines = [*plain, f"Corrected later, too long to stand here: the note{'s' if len(days) > 1 else ''} of {_days(days)}. Please read the correction{'s' if len(days) > 1 else ''} there."]
        if lines is None or not page and (len(lines) > 5 or _words(lines) > MOST_WORDS + 20):
            return None
        return {"lines": lines, "say": None if c.used and any(str(v["encounter_id"]) in c.said() and f for v, _, f in c.pages) else say, "today": now, "eye": q.eye if q.eye in ("OD", "OS") else None, "first": q.today, "over": over, "open": family is _page or bool(out.get("since")) or any(x.startswith("No entry") for x in plain)}
    return None
