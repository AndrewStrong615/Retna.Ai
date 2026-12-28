"""The story of a patient on one page, for a physician who asks "Chart, catch me up" or "What is still open?" (app/look_up.py calls it).

It arranges the rows of the chart by eye and by day and concludes nothing: no cause, no "better", no advice, no sentence of a note. What is counted is said with its number and its days, and what is
folded together ("7 times") only what is word for word the same. A question is understood only as a whole known wording; everything else is looked for as before. Pure: the public demo runs this same code.
"""
import datetime as dt
import re

from . import over_time, worked_out

I = re.I      # noqa: E741
_HER = r"(?:her|him|them|this (?:patient|chart|record)|the (?:patient|chart|record)|(?:her|his|their) (?:chart|record|history|eye history|eyes?|case))"
_ABOUT = rf"(?: (?:on|about|of|for|with) {_HER})?"
_STORY = re.compile(rf"(?:catch me up|bring me up to (?:speed|date)|get me up to (?:speed|date)|fill me in|brief me|update me|refresh my memory){_ABOUT}|remind me (?:of|about|who) {_HER}(?: is)?|"
                    rf"(?:an? |the |quick |short |brief )*(?:summary|overview|recap|story|timeline|background|run ?down)(?: so far)?{_ABOUT}|(?:her|his|their|the|this|patient)(?: patient's)? (?:whole |full |eye |ocular |patient )*(?:story|summary|timeline|overview|background)(?: so far)?|"
                    rf"(?:eye|ocular) history|(?:what is |what's )?(?:her|his|their) (?:eye |ocular |whole )?(?:history|story)|summari[sz]e {_HER}|who is this(?: patient)?|(?:tell me |all |everything (?:(?:there is|(?:you|we) (?:have|know)) )?)?(?:about|on file for) {_HER}|what (?:do|should) i (?:need to |have to |should )?know(?: about {_HER})?|what(?: is|'s) going on with {_HER}", I)
_ONE = re.compile(rf"(?:everything|all|all of it)(?: (?:there is|(?:you|we) (?:have|know)|that we have))? (?:about|on|for|in|of) (?:the |her |his |their )?(?P<eye>right|left) eye(?: only)?", I)
_OPEN = re.compile(r"(?:what|which things?)(?: is|'s| are)? (?:still |left )?(?:open|outstanding|pending|due|overdue|not done|undone)(?: (?:for|on|with) (?:her|him|them|this patient|the patient))?(?: now| today)?|(?:is |are )?(?:there )?(?:anything|something|things) (?:is |are )?(?:still |left )?(?:open|outstanding|pending|due|overdue|to do)(?: (?:for|on|with) (?:her|him|them|this patient|the patient))?(?: now| today)?|"
                   r"(?:is|are) (?:she|he|they|the patient|this patient) (?:over)?due for (?:anything|something)(?: now| today)?|what (?:is|are) (?:she|he|they|the patient|this patient) (?:over)?due for(?: now| today)?|what's (?:she|he) (?:over)?due for|(?:(?:are|is) there |has (?:she|he|they) )?(?:any |the |all |what |her |his )?(?:open|outstanding|pending|overdue) (?:items|things|tasks|orders|referrals|orders and (?:tasks|referrals))|(?:what|which) (?:orders|referrals|tasks|orders and referrals) are (?:still )?(?:open|outstanding|pending|overdue)|are (?:all )?(?:the |her |his )?(?:orders|referrals|tasks) (?:done|finished|complete|still open|open)|what(?: is|'s) left to (?:do|be done)|what (?:still )?(?:needs|has) to be done|what are we (?:still )?waiting for(?: (?:for|with) (?:her|him|them|this patient))?", I)
_POLITE = re.compile(r"^(?:(?:hey|ok|okay|and|so|please|can you|could you|would you|just|quickly|give me|show me|show|tell me|i need|i want|let me see|let's see)\b[ ,]*)+|[ ,]*(?:please|quickly|again|real quick|thanks|thank you)$", I)

SCANS = {"oct_macula": "OCT of the macula", "oct_nerve": "OCT of the optic nerve", "visual_field": "Visual field test", "fundus_photo": "Fundus photo", "outside_report": "Outside report"}
SIDES = {"OD": "right eye", "OS": "left eye", "OU": "both eyes"}
_EYES = re.compile(r"\b(?:right eye|left eye|both eyes)\b", I)      # "Dr. Lee, OD" is a title: an eye that stands there twice does no harm
_FOR_AN_EYE = re.compile(r"\b(?:eye|ophth\w*|drops?|gtts?|ointment|gel)\b|\d ?%", I)
CARE = ("order", "referral", "follow-up", "rx", "clinical", "letter", "call")      # the other kinds of task are about money and the system
NAMED = 12                                   # medicines that came off without a reason, named in one line


def _plain(question: str) -> str:
    t = " ".join(re.sub(r"[?.!]+\s*$", "", re.sub(r"[’‘]", "'", question)).split())
    while (s := _POLITE.sub("", t).strip(" ,")) != t:
        t = s
    return t


def understand(question: str) -> str | None:
    """'story', 'open' or None. "Catch me up on the left eye" shows both, each in a column of its own; "What is open in the left eye?" may mean an angle or a wound and is none of ours."""
    t = _plain(question)
    if _ONE.fullmatch(t):
        return "story"
    either = re.sub(r"[ ,]*\b(?:(?:on|for|in|of) )?(?:the |her |his )?(?:right|left|both) eyes?$", "", t, flags=I)
    return "story" if _STORY.fullmatch(either) else "open" if _OPEN.fullmatch(t) else None


def _day(x) -> dt.date | None:
    return x.date() if isinstance(x, dt.datetime) else dt.date.fromisoformat(x) if isinstance(x, str) else x


_on = worked_out._on


def _measured(visits: list[dict]) -> list[str]:
    """First and last, the highest and the lowest pressure, the best and the worst vision, each kind by itself; what has no number is named."""
    out = []
    rows = worked_out._values(visits, "iop")
    if rows:
        out.append("Pressure: " + _ends(rows, "iop", "iop", (("highest", "high"), ("lowest", "low"))))
    for k, name in (("va_cc", "with correction"), ("va_sc", "without correction")):
        rows = [{"on": v["on"], "v": v[k] + ("*" if v["corrected"] else ""), "raw": {**v, "va_cc": None, "va_sc": None, k: v[k]}} for v in visits if v[k]]
        if rows:
            out.append(f"Vision {name}: " + _ends(rows, "va", k, (("best", "best"), ("worst", "worst"))))
    return out


def _ends(rows: list[dict], m: str, k: str, extremes) -> str:
    if len(rows) <= 3:
        return worked_out._row(rows)
    out = [f"first {worked_out._row(rows[:1])}"]
    for word, which in extremes:
        out += [f"{word} " + re.sub(r" with(?:out)? correction \(", " (", p["v"]) for p in worked_out._peak(rows, m, which)]
    odd = worked_out._odd(rows, m)
    return ", ".join([*out, f"last {worked_out._row(rows[-1:])}", f"measured {len(rows)} times"]) + (f". {worked_out._no_number(odd)}" if odd else "")


def _treatments(rows: list[dict]) -> list[dict]:
    """Newest first. Those that follow each other and are word for word the same are one line with their number: a series of injections."""
    out = []
    for t in sorted(rows, key=lambda t: (t["done_on"], str(t.get("recorded_at") or ""), t["name"], t["drug"] or "", t["note"] or "")):
        name, last = t["name"] + (f": {t['drug']}" if t["drug"] else ", drug not recorded" if re.search("injection|implant", t["name"], I) else "") + (f". {t['note']}" if t["note"] else ""), out[-1] if out else None
        if last and last["text"] == name:
            last["n"], last["until"] = last["n"] + 1, t["done_on"]
        else:
            out.append({"on": t["done_on"], "until": t["done_on"], "text": name, "n": 1})
    return [{"on": t["on"], "until": t["until"], "text": t["text"] + (f", {t['n']} times" if t["n"] > 1 else "")} for t in out]


OLD = "brought from the old system"


def _over(run: dict) -> dict:
    """A medicine that came off the list, with the reason that was written then. An old system's line has no beginning here."""
    last = [line for line in run["lines"] if line["until"] == str(run["until"])]
    why, end = list(dict.fromkeys(line["why"].strip() for line in last if (line["why"] or "").strip())), _day(run["until"])
    if why and any(not (line["why"] or "").strip() for line in last):
        why.append("no reason written at another line of it")
    name = run["name"] + run.get("side", "")
    return {"on": run["since"] if run["known"] else end, "until": end, "text": f"{name}, on the medication list{'' if run['known'] else f' ({OLD}, since when is not known)'}. Came off: {'; '.join(why)}" if why else name, "why": bool(why), "known": run["known"]}


def _stands(run: dict) -> str:
    """A medicine that is on the list, with the directions of every line that stands and their own day when they are newer."""
    def new(line):
        """The day these directions began, or None: with the medicine itself, or nobody knows. A line that goes on with the words of the one before it is no change."""
        first, chain = line["since"], [line]
        while more := [x for x in run["lines"] if x["sig"] == line["sig"] and x not in chain and x["since"] <= first and (x["until"] is None or x["until"] >= first)]:
            chain += more
            first = min(x["since"] for x in more)
        return first if first != str(run["since"]) and all(x["known"] for x in chain) else None
    sigs = list(dict.fromkeys(line["sig"] + (f" (since {_on(day)})" if (day := new(line)) else "") for line in run["lines"] if not line["until"] and line["sig"]))
    use = "".join(f". {x}" for x in dict.fromkeys(line.get("use") for line in run["lines"] if line.get("use")))
    return f"{run['name']}{run.get('side', '')}{', ' + ' / '.join(sigs) if sigs else ''}. {'On the list since ' + _on(run['since']) if run['known'] else OLD[0].upper() + OLD[1:]}{use}"


def _changed(run: dict) -> list[dict]:
    """Lines of it that came off while another one stood or followed: "burning" is news also when the bottle is used again, and so are other directions."""
    out = []
    for line in run["lines"]:
        why = (line["why"] or "").strip()
        if not line["until"] or line["until"] == str(run["until"]) or not (why or any(x["sig"] != line["sig"] for x in run["lines"])):
            continue
        end = _day(line["until"])
        out.append({"on": _day(line["since"]) if line["known"] else end, "until": end,
                    "text": f"{run['name']}{run.get('side', '')}{', ' + line['sig'] if line['sig'] else ''}, on the medication list. This line came off, another one {'stands' if not run['until'] else 'followed' if any(x['since'] >= line['until'] for x in run['lines'] if x is not line) else 'was on the list as well'}: {why or 'no reason written'}"})
    return out


def _problem(p: dict, days: dict, by_id: dict) -> dict:
    since, old = days.get(p.get("encounter_id")) or _day(p["recorded_at"]), p.get("source") == "old system"
    if p["status"] == "active":
        return {"on": since, "text": f"{p['description']}. {OLD[0].upper() + OLD[1:] + ' on' if old else 'On the list since'} {_on(since)}"}
    off, new = _day(p.get("ended_at")), by_id.get(str(p.get("replaced_by")))
    if new:
        return {"on": days.get(new.get("encounter_id")) or off or since, "until": None, "text": f"Problem list: {p['description']} was changed to {new['description']}"}
    return {"on": off or since, "until": None, "text": f"{'Off the problem list' if off else 'Off the problem list (when is not recorded, this is the day it was put on)'}: {p['description']}" + (f". {p['ended_reason']}" if p.get("ended_reason") else "")}


def _out(e: dict) -> dict:
    on, until = str(e["on"]), str(e.get("until") or e["on"])
    return {"on": on, "until": until if until != on else None, "text": e["text"]}


def _part(problems, runs, given, more, days, by_id) -> dict:
    """What stands now and what has been, for one eye or for the rest."""
    ended = [_over(r) for r in runs if r["until"]]
    events = [*(_problem(p, days, by_id) for p in problems if p["status"] not in ("active", "mistake")), *_treatments(given), *(e for e in ended if e["why"]), *(e for r in runs for e in _changed(r)), *more]
    events.sort(key=lambda e: (e.get("until") or e["on"], e["on"], e["text"]), reverse=True)
    quiet = sorted((e for e in ended if not e["why"]), key=lambda e: (e["until"], e["text"]), reverse=True)
    names = [f"{e['text']} ({_on(e['on']) + ' to ' if e['known'] else 'until '}{_on(e['until'])})" for e in quiet]
    now = [_stands(r) for r in runs if not r["until"]]
    return {"problems": [e["text"] for e in sorted((_problem(p, days, by_id) for p in problems if p["status"] == "active"), key=lambda e: (e["on"], e["text"]))],
            "medicines": now, "events": [_out(e) for e in events], "quiet": ", ".join(names[:NAMED]) + (f" and {len(names) - NAMED} more" if len(names) > NAMED else "")}


def _due(d: dt.date, today: dt.date) -> str:
    return f"due {_on(d)}" + (f" ({(today - d).days} days ago)" if d < today else "")


def _eye(row: dict) -> str:
    return f" ({SIDES[row['eye']]})" if row.get("eye") in SIDES else ""


def _taken(s: dict, days: dict) -> tuple[dt.date, str]:
    """The day of a scan, for the order and in words. Without one of its own: the visit it was filed on, and it says so."""
    if s.get("study_local") or s.get("study_at"):
        return (on := _day(s.get("study_local") or s["study_at"])), f"of {_on(on)}"
    visit, filed = days.get(s.get("encounter_id")), _day(s["created_at"])
    return visit or filed, f"with no date, of the visit of {_on(visit)}" if visit else f"with no date, filed {_on(filed)}"


CALLS = {"waiting": "not answered yet", "callback": "a doctor said \"I will call\"", "told": "answered, and the patient was not reached yet"}


def open_tasks(chart: dict, today: dt.date, kinds: tuple) -> list[str]:
    """Open tasks of these kinds: the urgent ones first, then by the day they are due."""
    tasks = []
    for t in chart["tasks"]:
        if t["status"] == "open" and t["kind"] in kinds:
            when = f", {_due(_day(t['due_on']), today)}" if t.get("due_on") else f", since {_on(_day(t['created_at']))}" if t.get("created_at") else ""
            tasks.append((not t.get("urgent"), str(t.get("due_on") or "9999"), f"{'Urgent: ' if t.get('urgent') else ''}{t['title']}{'' if {x.lower() for x in _EYES.findall(t['title'])} == {SIDES.get(t.get('eye'))} else _eye(t)}{when}"))
    return [text for *_k, text in sorted(tasks)]


def allergies(chart: dict) -> list[str]:
    """The allergy list in words. An empty one is "none" only when the patient said so."""
    went = (chart.get("asked") or {}).get("allergies") or {}
    return sorted(a["substance"] + (f" ({more})" if (more := ", ".join(x for x in (a["reaction"], a["severity"]) if x)) else "") for a in chart["allergies"]) or (
        ["the patient said there are none" + (f", asked {_on(went['asked_on'])}" if went.get("asked_on") else "")] if went.get("known_none") else ["none recorded, which is not the same as no known allergies"])


def _still_open(chart: dict, today: dt.date, days: dict) -> list[str]:
    out = [f"Not signed: the visit of {_on(v['date_of_service'])}" for v in sorted(chart["encounters"], key=lambda v: v["date_of_service"]) if v["status"] in ("queued", "in-progress") and v["date_of_service"] < today]
    out += [f"{'Reason of a booking' if c.get('appointment_id') else 'Phone call'} of {_on(_day(c['taken_at']))}, {CALLS[c['state']]}: {c['said']}" for c in sorted(chart["calls"], key=lambda c: (str(c["taken_at"]), c["said"])) if c.get("state") in CALLS]
    scans = []
    for s in chart["imaging"]:
        state = ("read, and all its pictures were taken off since" if s.get("no_images_left") else "its pictures changed since it was read") if s.get("read_outdated_at") else None if s.get("interpretation") or s.get("no_images_left") else "no picture stored" if s.get("has_images") is False else "not read yet"
        if state:
            on, said = _taken(s, days)
            scans.append((on, f"{SCANS.get(s['kind'], s['kind'].replace('_', ' '))}{_eye(s)} {said}: {state}"))
    out += [text for _d, text in sorted(scans)]
    out += open_tasks(chart, today, CARE)
    out += [f"Note for the next visit, said on {_on(n['said_on'])}: {n['words']}" for n in chart.get("next_time") or [] if not n["ended_on"]]
    out += [f"Return visit, not booked: {_due(r['due_on'], today)}{': ' + r['reason'] if r['reason'] else ''}" for r in sorted(chart["recalls"], key=lambda r: (r["due_on"], r["reason"] or "")) if r["status"] == "due"]
    booked = sorted((a for a in chart["appointments"] if a["status"] == "scheduled"), key=lambda a: (str(a["starts_at"]), a["reason"] or ""))
    return out + [f"{'Booked' if (on := _day(a['starts_at'])) >= today else 'Was booked, and what became of it is not written down'}: {_on(on)}{': ' + a['reason'] if a['reason'] else ''}" for a in booked]


def _visits(chart: dict) -> list[str]:
    days = sorted(v["date_of_service"] for v in chart["encounters"] if v["status"] in ("signed", "billed"))
    if not days:
        return ["No signed visit here yet."]
    out = [f"One signed visit here, on {_on(days[0])}." if len(days) == 1 else f"{len(days)} signed visits here, the first on {_on(days[0])}, the last on {_on(days[-1])}."]
    if len(days) > 2:
        n, a, b = max(((b - a).days, a, b) for a, b in zip(days, days[1:]))
        out.append(f"The longest time between two of them: {_on(a)} to {_on(b)} ({n} days).")
    missed = sorted(_day(a["starts_at"]) for a in chart["appointments"] if a["status"] in ("no-show", "left"))
    if missed:
        out.append(f"{'One appointment' if len(missed) == 1 else f'{len(missed)} appointments'} missed or left without being seen, {'on' if len(missed) == 1 else 'the last on'} {_on(missed[-1])}.")
    return out


def _scans(chart: dict, days: dict) -> list[str]:
    """How many of each kind, and the last one, for each eye by itself: the last one of all may be of the other eye."""
    rows: dict = {}
    for s in chart["imaging"]:
        if not s.get("no_images_left") and s.get("has_images") is not False:
            rows.setdefault(SCANS.get(s["kind"], s["kind"].replace("_", " ")), {}).setdefault(SIDES.get(s.get("eye"), "no eye recorded"), []).append(_taken(s, days))
    return [f"{kind}: " + "; ".join(f"{eye} {len(got)} on file, {'the last ' if len(got) > 1 else ''}{max(got)[1]}" for eye in (*SIDES.values(), "no eye recorded") if (got := of.get(eye))) for kind, of in sorted(rows.items())]


def answer(question: str, chart: dict, today: dt.date) -> dict | None:
    """None = another question. {"only_open", "eyes": [{"eye", "measured", "problems", "medicines", "events", "quiet"}], "rest": the same without an eye, "allergies", "visits", "scans", "open", "star"}"""
    kind = understand(question)
    if not kind:
        return None
    days = {v["encounter_id"]: v["date_of_service"] for v in chart["encounters"]}
    still = _still_open(chart, today, days)
    if kind == "open":
        return {"only_open": True, "only": None, "open": still, "eyes": [], "rest": None, "allergies": [], "visits": [], "scans": [], "star": False}
    data, by_id = over_time.build(chart, today), {str(p["problem_id"]): p for p in chart["problems"]}
    of_an_eye, rest, eyes = (lambda e: e in ("OD", "OS", "OU")), [], []
    given = [t for t in chart["treatments"] if not t.get("removed_at")]
    sent = [{"on": _day(t["done_at"]) or _day(t["created_at"]), "text": f"{t['title']}: {'done' if t['status'] == 'done' else 'not done'}, {t['resolution']}", "eye": t.get("eye")}
            for t in chart["tasks"] if t["kind"] == "referral" and t["status"] != "open" and t.get("resolution") and not t["resolution"].startswith("out of date: ")]
    for eye in ("OD", "OS"):
        mine, runs = lambda x: x["eye"] in (eye, "OU"), []      # noqa: B023, E731
        for r in over_time._runs(chart, eye, today, any_drug=True):
            if not (r["tablet"] or r["no_eye"]):
                runs.append(r)
        eyes.append({"eye": eye, "measured": _measured(data[eye]["visits"]), "target": next((f"Target pressure {t['mmhg']} mmHg, set {_on(t['on'])}" for t in data[eye]["targets"][-1:] if t["mmhg"]), None),
                     **_part([p for p in chart["problems"] if mine(p)], runs, [t for t in given if mine(t)], [e for e in sent if mine(e)], days, by_id)})
    # tablets, and what has no eye: once, not once for each eye. A tablet entered for one eye keeps what was entered, and a drop without an eye is not passed off as one for the whole patient
    for of in (("NA", None, "OU"), ("OD",), ("OS",)):
        for r in over_time._runs({**chart, "medications": [m for m in chart["medications"] if m["eye"] in of]}, "OD" if len(of) > 1 else of[0], today, any_drug=True):
            if r["tablet"] or r["no_eye"]:
                rest.append({**r, "side": f" (entered for the {SIDES[of[0]]})" if len(of) == 1 else " (no eye recorded)" if r["no_eye"] and (r["kind"] or _FOR_AN_EYE.search(r["name"])) else ""})
    body = _part([p for p in chart["problems"] if not of_an_eye(p["eye"])], rest, [t for t in given if not of_an_eye(t["eye"])], [e for e in sent if not of_an_eye(e["eye"])], days, by_id)
    body["medicines"].sort()
    if only := (m := _ONE.fullmatch(_plain(question))) and ("OD" if m["eye"].lower() == "right" else "OS"):      # one eye by itself: the page says that the other one is left out
        eyes = [e for e in eyes if e["eye"] == only]
    return {"only_open": False, "only": only or None, "eyes": eyes, "rest": body, "allergies": allergies(chart), "visits": _visits(chart), "scans": _scans(chart, days), "open": still,
            "star": any("*" in x for e in eyes for x in e["measured"])}
