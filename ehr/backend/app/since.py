"""What changed since the last visit, since the laser, since January? (the visit assistant; app/look_up.py calls it)

Every line is a row of this chart with the day it was written for: a medicine put on or taken off the list, a problem, an allergy, a treatment, a scan, a call, an order, a missed appointment, a
corrected note. Beside them the pressure and vision before that day, on it and after it. It arranges and concludes nothing: not that something is better, nor that nothing changed for the patient.
A question counts only as a whole known wording, and the day that was taken is always named. Pure: the public demo runs this same code.
"""
import datetime as dt
import re

from . import look_up, over_time, story, told_meds, who, worked_out

I = re.I      # noqa: E741
MOST = 40                                   # rows of one group; how many more there are is said
_on, _day = story._on, story._day
_HER = r"(?: (?:for|with|on|about|to|in) (?:her|him|them|this patient|the patient|(?:her|his|their|the) (?:chart|record)))?"
_CHANGED = (r"(?:what(?:'?s| has| is)?(?: (?:all|else))? (?:changed|happened|new|different|been done|been going on)|what changes(?: (?:are|were) there)?|(?:(?:is|was|are|were) (?:there )?)?(?:anything|something)(?: else)? (?:new|different|changed)|"
            r"(?:has |did )(?:anything|something)(?: else)? (?:change|changed|happen|happened|been changed)|(?:any |all |the |show(?: me)?(?: the| all)? )?changes|(?:any|what is the|what's the) news)" + _HER)
_NEW = r"(?:what(?:'?s| has| is) (?:changed|new|different)|what changed|(?:(?:is|are) )?(?:there )?(?:anything|something) (?:new|different)|(?:has )?(?:anything|something) changed|any changes|any news|what is different|what'?s the news)" + _HER      # these mean the last visit; "what happened?" does not say since when
_VISIT = r"(?:visit|exam|appointment|time|note)"
_LAST = (rf"(?:(?:since|after|from|compared (?:to|with)|versus|vs) (?:(?:the|her|his|their|our) )?(?:last|previous|most recent) {_VISIT}(?: here)?|since (?:the )?last time (?:we saw (?:her|him|them)|(?:she|he) was (?:here|seen|in))|"
         r"since we (?:last saw|saw) (?:her|him|them)(?: last)?|since (?:she|he) (?:was|has been) (?:last )?(?:here|seen|in)(?: last)?|since (?:she|he) last came(?: in)?)")
_BETWEEN = r"between (?:(?:the|her|his|their) )?(?:last )?(?:two |2 )?visits"
_MINE = rf"(?:since|after) (?:i (?:last saw|saw|last examined) (?:her|him|them|this patient)(?: last)?|(?:the )?last time i saw (?:her|him|them|this patient)|my last {_VISIT}(?: with (?:her|him|them))?)"
_AFTER = r"(?:since|after|following) (?:(?:the|her|his|their) )?(?P<what>[a-z][a-z0-9 .-]{1,60}?)"
_EYE = r"(?:,? (?:in|on|for|of) (?:the |her |his )?(?:right|left|both) eyes?|,? (?:right|left|both) eyes?)?"
_FORMS = [("last", re.compile(rf"{_NEW}{_EYE}", I)), *((k, re.compile(p, I)) for k, tail in (("between", _BETWEEN), ("last", _LAST), ("mine", _MINE), ("event", _AFTER)) for p in (rf"{_CHANGED}{_EYE},? {tail}{_EYE}", rf"{tail}{_EYE},? {_CHANGED}{_EYE}"))]
_WINDOW = re.compile(rf"{_CHANGED}{_EYE}", I)      # with a period beside it, which was taken out of the question
_POLITE = re.compile(r"^(?:(?:hey|ok|okay|and|so|please|can you|could you|tell me|do you know|i want to know|quickly)\b[ ,]*)+|[ ,]*(?:please|again|thanks|thank you|quickly)$", I)


def understand(question: str, dated: bool = False) -> tuple[str, str | None] | None:
    """("last" | "mine" | "between" | "event" | "window", the words of the event). dated: a period was taken out of it, and then nothing but "what happened" may be left."""
    t = " ".join(re.sub(r"[?.!]+\s*$", "", re.sub(r"[’‘]", "'", question)).split())
    while (s := _POLITE.sub("", t).strip(" ,")) != t:
        t = s
    if dated:
        return ("window", None) if _WINDOW.fullmatch(t) else None
    for kind, rx in _FORMS:
        if m := rx.fullmatch(t):
            return kind, m["what"] if kind == "event" else None
    return None                             # "what happened?" with no day


def _eye(e) -> str:
    return f" ({story.SIDES[e]})" if e in story.SIDES else ""


def _lists(chart: dict, days: dict) -> list[tuple]:
    """(day, text) of everything on the medication and problem list that was put on, changed or taken off. Day None: it came off, and nobody wrote down when."""
    out = []
    word = lambda x: (x.get("name") or x.get("description") or "").strip().lower()      # noqa: E731
    for rows, key, name, what, end in ((chart["medications"], "med_id", "medication list", lambda m: f"{m['name']}{', ' + m['sig'] if m.get('sig') else ''}{_eye(m['eye'])}", "stopped_at"),
                                       (chart["problems"], "problem_id", "problem list", lambda p: p["description"] + ("" if p["eye"] in story.SIDES and story.SIDES[p["eye"]] in p["description"].lower() else _eye(p["eye"])), "ended_at")):
        wrong = lambda x: x.get("mistake") or x["status"] == "mistake"      # noqa: E731
        by, began = {str(x[key]): x for x in rows}, lambda x: days.get(x.get("encounter_id")) or _day(x["recorded_at"])
        now = {word(x) for x in rows if x["status"] == "active" and not wrong(x)}
        # what was new then must not read as current, nor as gone when the same stands on the list in another line
        gone = lambda x: "" if x["status"] == "active" else ". Changed later" if str(x.get("replaced_by")) in by else ". That line came off, and it is on the list now" if word(x) in now else ". Not on it any more"      # noqa: E731, B023
        followed = set()
        for x in rows:
            if x["status"] == "active" and not wrong(x):
                continue
            off = days.get(x.get("stopped_encounter")) or _day(x.get(end))
            new, why = by.get(str(x.get("replaced_by"))), (x.get("stopped_reason") or x.get("ended_reason") or "").strip()
            if new and not wrong(x):
                on = days.get(new.get("encounter_id")) or off or began(new)
                followed.add(str(new[key]))
                out.append((on, f"Changed on the {name}: {what(x)}, now {what(new)}" + (f". {why}" if why else "") + gone(new)))
            elif off or not wrong(x):
                out.append((off, f"{'Taken off' if wrong(x) else 'Off'} the {name}{' as a mistake' if wrong(x) else ''}: {what(x)}" + (f". {why}" if why else "" if wrong(x) else ". No reason written")))
        for x in rows:
            if not wrong(x) and str(x[key]) not in followed:
                out.append((began(x), f"{'Brought from the old system, now on the ' + name if x.get('source') == 'old system' else 'New on the ' + name}: {what(x)}{gone(x)}"))
    return out


def _rows(chart: dict, today: dt.date, days: dict) -> list[tuple]:
    """(day, rank, text): everything of the chart that has a day. The rank only keeps the order of one day the same everywhere.
    A fourth value = the day it is about: it was written down on `day`, and is left out when the entry itself is shown."""
    out = [(on, 1, text) for on, text in _lists(chart, days) if on]
    old = lambda a: f"Brought from the old system, now on the allergies: {a['substance']}" if a.get("source") == "old system" else f"New allergy on the list: {a['substance']}"      # noqa: E731
    out += [(_day(m["use_on"]), 1, f"Said about {m['name']}{_eye(m['eye'])} on the medication list: {told_meds.used(m)}") for m in chart["medications"] if m.get("use_kind") and m["status"] == "active" and not m.get("mistake")]
    out += [(day, 1, f"Said at a visit, the medication list is not checked yet: {words}") for day, words in told_meds.unchecked(chart.get("tasks") or [])]
    now = {a["substance"].strip().lower() for a in chart["allergies"]}
    off = lambda a: "" if not a.get("removed_at") else f". That entry was taken off on {_on(_day(a['removed_at']))}, and {a['substance']} is on the list now" if a["substance"].strip().lower() in now else f". Not on it any more, taken off on {_on(_day(a['removed_at']))}"      # noqa: E731
    out += [(_day(a["recorded_at"]), 0, old(a) + (f" ({a['reaction']})" if a["reaction"] else "") + off(a)) for a in [*chart["allergies"], *(chart.get("allergies_off") or [])]]
    out += [(_day(a["removed_at"]), 0, f"Taken off the allergies: {a['substance']}" + (f". {a['removed_reason']}" if a.get("removed_reason") else "")) for a in chart.get("allergies_off") or [] if a.get("removed_at")]
    for t in chart["treatments"]:
        name = t["name"] + (f": {t['drug']}" if t["drug"] else "") + _eye(t["eye"])
        if not t.get("removed_at") and t.get("recorded_at") and _day(t["recorded_at"]) > t["done_on"]:
            out.append((_day(t["recorded_at"]), 2, f"Written down that day: treatment of {_on(t['done_on'])}, {name}" + (f". {t['note']}" if t["note"] else ""), t["done_on"]))
        out.append((_day(t["removed_at"]), 2, f"Taken off the treatments as a mistake: {name} of {_on(t['done_on'])}") if t.get("removed_at") else (t["done_on"], 2, f"Treatment: {name}" + (f". {t['note']}" if t["note"] else "")))
    for s in chart["imaging"]:
        if s.get("no_images_left"):          # what was read on them, nobody can see any more
            if s.get("read_outdated_at"):
                out.append((_day(s["read_outdated_at"]), 3, f"All pictures taken off after they were read: {story.SCANS.get(s['kind'], s['kind'].replace('_', ' '))}{_eye(s.get('eye'))} {story._taken(s, days)[1]}"))
            continue
        name, (on, said) = f"{story.SCANS.get(s['kind'], s['kind'].replace('_', ' '))}{_eye(s.get('eye'))}", story._taken(s, days)
        words, read = (s.get("interpretation") or "").strip(), _day(s.get("reviewed_at"))
        state = "no picture stored" if not words and s.get("has_images") is False else "not read yet" if not words else f"read before its pictures changed: {words}" if s.get("read_outdated_at") else f"read: {words}"
        out.append((on, 3, f"{name}{', ' + said if said.startswith('with no date') else ''}, {state}"))
        changed, filed = _day(s.get("read_outdated_at")), _day(s.get("created_at"))
        if words and read and read > on:
            out.append((read, 3, f"Read on that day: {name} {said}: {words}" + (f". Its pictures changed after that, on {_on(changed)}" if changed else "")))
        if words and changed:
            out.append((changed, 3, f"Pictures changed after they were read: {name} {said}. It was not read again"))
        if filed and filed > on:
            out.append((filed, 3, f"Filed that day: {name} {said}, {state}", on))
    for c in chart["calls"]:
        said = [a["words"] for a in c["answers"] if a["words"]]
        if not any(a["answer"] == "mistake" for a in c["answers"]):
            out.append((_day(c["taken_at"]), 4, f"{'Reason of a booking' if c.get('appointment_id') else 'Phone call'}: {c['said']}" + (f". Answered: {'; '.join(said)}" if said else ". No answer in words on file")))
    for t in chart["tasks"]:
        if t["kind"] in ("order", "referral") and not (t.get("resolution") or "").startswith("out of date: "):
            title = t["title"] + ("" if {x.lower() for x in story._EYES.findall(t["title"])} == {story.SIDES.get(t.get("eye"))} else _eye(t.get("eye")))
            made = days.get(t.get("encounter_id")) or _day(t.get("created_at"))
            if made:
                out.append((made, 5, f"{'Ordered' if t['kind'] == 'order' else 'Referred'}: {title}" + (". Still open" if t["status"] == "open" else "")))
            if t["status"] != "open" and _day(t.get("done_at")):
                out.append((_day(t["done_at"]), 5, f"{title}: {'done' if t['status'] == 'done' else 'not done'}" + (f", {t['resolution']}" if t.get("resolution") else "")))
    for n in chart.get("next_time") or []:
        out.append((n["said_on"], 5, f"Note for the next visit: {n['words']}" + ("" if n["ended_on"] else ". Still open")))
        if n["ended_on"]:
            out.append((n["ended_on"], 5, f"Note for the next visit, done: {n['words']}"))
    kinds = {"no-show": "Missed appointment (no-show)", "left": "Left without being seen", "cancelled": "Cancelled appointment of that day"}
    for a in chart["appointments"]:
        day, why = _day(a["starts_at"]), f": {a['reason']}" if a["reason"] else ""
        if a["status"] in kinds:
            out.append((day, 6, kinds[a["status"]] + why))
        elif a["status"] == "scheduled" and day < today:
            out.append((day, 6, "Was booked, and what became of it is not written down" + why))
    for n in chart["notes"]:
        c, of = n["content"], days.get(n["encounter_id"])
        if n["kind"] == "amendment" and of:
            for text in ([f": {' '.join(str(c['text']).split())}"] if c.get("text") else []) + ([", the codes of its bill"] if c.get("billing_codes") else []):
                out.append((_day(n["created_at"]), 7, f"The note of {_on(of)} was corrected{text}"))
    out += [(_day(t["set_at"]), 8, f"Target pressure{_eye(t['eye'])}: {str(t['mmhg']) + ' mmHg' if t['mmhg'] else 'none any more'}") for t in chart.get("targets") or []]
    # only the newest row of a visit is on the chart; one with a reason stands in the place of the one written at the visit
    of = lambda r: f" of the visit of {_on(r['date_of_service'])}" if r.get("reason") and r.get("date_of_service") else ""      # noqa: E731
    what = lambda r: "withdrawn" if r.get("withdrawn") else "corrected or confirmed" if r.get("reason") else "written"      # noqa: E731
    out += [(_day(r["created_at"]), 9, f"{'Glasses' if r['kind'] == 'glasses' else 'Contact lens'} prescription{of(r)} {what(r)}" + (f": {r['reason']}" if r.get("reason") else "") + ("" if r.get("withdrawn") else look_up.ended(r))) for r in chart.get("prescriptions") or [] if (r.get("standing") or {}).get("state") != "unsigned"]
    return out


def _measured(visits: list[dict], since: dt.date, until: dt.date, exact: bool, visit: bool) -> list[str]:
    """Pressure and each kind of vision: the last time before, that day, and after it. visit: that day is a visit, and its numbers come first."""
    out, a, b = [], str(since), str(until)
    for name, m, k in (("Pressure", "iop", "iop"), ("Vision with correction", "va", "va_cc"), ("Vision without correction", "va", "va_sc")):
        rows = [{"on": v["on"], "v": v[k] + ("*" if v["corrected"] else ""), "raw": v if m == "iop" else {**v, "va_cc": None, "va_sc": None, k: v[k]}} for v in visits if v[k]]
        last = lambda rows: [r for r in rows if r["on"] == rows[-1]["on"]]      # noqa: E731  # two visits on one day: both numbers
        before, same, after = [r for r in rows if r["on"] < a], [r for r in rows if exact and r["on"] == a], [r for r in rows if (a < r["on"] if exact else a <= r["on"]) and r["on"] <= b]
        if not rows or not (before or same or after):
            continue
        parts = [f"before {worked_out._row(last(before))}" if before else "not measured before"]
        if visit:
            parts = [f"{', '.join(r['v'] for r in same)} at that visit" if same else "not measured at that visit", f"{', '.join(r['v'] for r in last(before))} the time before ({_on(before[-1]['on'])})" if before else "not measured before"]
        elif exact:
            parts.append(f"that day {', '.join(r['v'] for r in same)}" if same else "not measured that day")
        if after:
            told = worked_out._told(after, m)
            parts.append(f"{'after it' if exact else 'in that time'} {'; '.join(told)}")
        elif not exact:
            parts.append("not measured in that time")
        out.append(f"{name}: {', '.join(parts)}")
    return out


def _event(words: str, eye: str | None, data: dict) -> dict | None:
    """The newest treatment or medicine of that name, and every other one that may have been meant."""
    a = worked_out.understand(f"pressure since {words}")
    if not a or a.form != "around" or not a.kind or a.kind == "cataract" and a.began and not re.search(r"surg|operat|phaco|extract", words, I):
        return None                         # "since the cataract started" is about the disease
    found, maybe, brand = {}, {}, set()
    for k in ("OD", "OS"):
        for events, unsure in worked_out._events(a, data[k]):
            for e in events:
                stood = ("off the list " if a.ended else "on the list since " if e["known"] else "brought from the old system, when it was begun is not known, ") if e["lasts"] else ""
                found.setdefault((e["on"], f"{e['name']}", stood), set()).add(k)
                brand |= {e["note"]} if e.get("note") else set()
            for x in unsure:
                maybe.setdefault((x["on"], x["name"]), set()).add(k)
    if eye in story.SIDES:
        found, maybe = ({what: eyes for what, eyes in some.items() if eye in eyes} for some in (found, maybe))
    side = lambda eyes: story.SIDES[min(eyes)] if len(eyes) == 1 else "both eyes"      # noqa: E731
    rows = sorted((on, f"{name} ({side(eyes)}), {stood}{_on(on)}") for (on, name, stood), eyes in found.items())
    if not rows:
        return None
    # "since we started timolol", "since timolol": not since its dose was changed. "Since the Eylea" with injections alone: the newest
    first = a.nth == "first" or a.nth is None and not a.ended and (a.began or a.kind == "drug" and all(stood for _on, _name, stood in found))
    one = rows[0] if first else rows[-1]
    others = [t for r, t in rows if (r, t) != one]
    notes = ([f"Also on file: {'; '.join(others[-6:])}{f' and {len(others) - 6} more' if len(others) > 6 else ''}. Shown is what came after the {'first' if first else 'newest'} one."] if others else [])
    if maybe := [f"{name}{'' if 'eye not recorded' in name else f' ({side(eyes)})'} {_on(on)}" for (on, name), eyes in sorted(maybe.items(), reverse=True)]:
        notes.append(f"May have been one as well: {'; '.join(maybe[:4])}{f'; and {len(maybe) - 4} more' if len(maybe) > 4 else ''}.")
    notes += [f"{x}." for x in sorted(brand)]
    return {"day": dt.date.fromisoformat(one[0]), "title": f"Since {one[1]}", "notes": notes}


def answer(question: str, text: str, since: dt.date | None, until: dt.date | None, named: set[str], chart: dict, today: dt.date) -> dict | None:
    """text: the question without its period (look_up._period). named: the eyes it names. None = another question.
    {"title", "notes", "eyes": [{"eye", "lines"}], "groups": [{"title", "rows": [{"on", "text"}], "more"}], "star", "last": counted from one day, "period"}"""
    dated = since is not None or until is not None
    if not (asked := understand(text if dated else question, dated)):
        return None
    kind, words = asked
    days, data, notes, exact = {v["encounter_id"]: v["date_of_service"] for v in chart["encounters"]}, over_time.build(chart, today), [], kind != "window"
    signed = sorted((v for v in chart["encounters"] if v["status"] in ("signed", "billed")), key=lambda v: v["date_of_service"])
    visit, eye = None, next(iter(named)) if len(named) == 1 else None
    if kind == "between":
        met = sorted({v["date_of_service"]: v for v in signed}.values(), key=lambda v: v["date_of_service"])
        if len(met) < 2:
            return {"title": "Fewer than two signed visits here yet", "notes": [], "eyes": [], "groups": [], "star": False, "last": False, "period": None}
        visit, since, until, title = met[-2], met[-2]["date_of_service"], met[-1]["date_of_service"], f"From the signed visit of {_on(met[-2]['date_of_service'])} to the last one, {_on(met[-1]['date_of_service'])}"
    elif kind in ("last", "mine"):
        mine = [v for v in signed if kind == "last" or chart.get("me") and str(v.get("provider_id")) == str(chart["me"])]
        if not mine:
            return {"title": "No signed visit here yet" if kind == "last" or not signed else "You have no signed visit with this patient here", "notes": [], "eyes": [], "groups": [], "star": False, "last": False, "period": None}
        visit = mine[-1]
        since, title = visit["date_of_service"], f"Since {'the last signed visit here' if kind == 'last' else 'your last signed visit'}, {_on(visit['date_of_service'])} ({who._ago(visit['date_of_service'], today)})"
    elif kind == "event":
        if len(named) > 1 or not (e := _event(words, eye, data)):      # "in the right eye since the injection in the left eye": only the entries
            return None
        since, title, notes = e["day"], e["title"], e["notes"]
    else:
        title = f"From {_on(since)} to {_on(until)}" if since and until else f"Since {_on(since)}" if since else f"Until {_on(until)}"
        since = since or dt.date.min
    end = until or today
    rows = [r[:3] for r in _rows(chart, today, days) if (since <= r[0] <= end or r[0] > today and until is None and r[2].startswith("Cancelled")) and not (len(r) > 3 and since <= r[3] <= end)]
    if eye in story.SIDES:
        notes = [*notes, f"Asked for the {story.SIDES[eye]}. Both eyes are shown, and every entry of one eye names it."]
    if lost := sorted(text for on, text in _lists(chart, days) if not on):
        notes = [*notes, "No day is written down for: " + "; ".join(lost[:4]) + (f"; and {len(lost) - 4} more" if len(lost) > 4 else "") + "."]
    for v in chart["encounters"]:
        d = v["date_of_service"]
        if since <= d <= end and v is not visit and (d < today or v["status"] in ("signed", "billed")) and v["status"] != "cancelled":
            rows.append((d, -1, f"Visit{'' if v['status'] in ('signed', 'billed') else ', not signed yet, so its numbers are not counted'}{': ' + v['chief_complaint'] if v['chief_complaint'] else ''}"))
        late = _day(v.get("signed_at")) if v["status"] in ("signed", "billed") else None
        if late and d < since <= late <= end:
            rows.append((late, -1, f"The visit of {_on(d)} was signed that day. What its note put on or took off the lists stands under {_on(d)}"))
    rows.sort(key=lambda r: (-r[0].toordinal(), r[1], r[2]))
    group = lambda name, of: [{"title": name, "rows": [{"on": str(d), "text": t} for d, _k, t in of[:MOST]], "more": max(0, len(of) - MOST)}] if of else []      # noqa: E731
    groups = group("After it", [r for r in rows if r[0] > since]) + group("On the day of that visit" if visit else "On that day", [r for r in rows if r[0] == since]) if exact else group("What happened, newest first", rows)
    eyes = [{"eye": e, "lines": _measured(data[e]["visits"], since, end, exact, bool(visit))} for e in ("OD", "OS")]
    return {"title": title, "notes": notes, "eyes": eyes, "groups": groups, "star": any("*" in x for e in eyes for x in e["lines"]), "last": exact, "period": [str(since) if since != dt.date.min else None, str(until) if until else None]}
