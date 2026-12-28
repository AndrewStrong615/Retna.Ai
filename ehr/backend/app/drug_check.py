"""The drug check of one visit: the one entry that the draft, the saved working draft, the live check and /sign all use, so they always agree.

It compares, with the same table (drug_labels.py) and the same two loudnesses (cds.py: "stop" = a label rules it out, "info" = one quiet line):
- every prescription of the note with the allergies and diseases on the chart and with those said today;
- every drug given at the visit (the one chosen in "Done today") for the eye it went into, and povidone-iodine, which stands on the eye before
  every injection. Here the diagnoses of today's note count too: "endophthalmitis, left eye" may not be on the problem list yet;
- a short list of drug pairs, the same drug twice in one eye, and the one age limit (drug_labels.PAIRS, TWICE, AGES).
Every other pair of drugs is not compared.
"""
import datetime as dt
import re
from itertools import combinations

from . import cds, diseases, med_list, said_risks, told_meds
from . import drug_labels as labels
from .treatments import NEEDS_DRUG, done

ANTISEPTIC = {"name": "povidone-iodine", "eye": "NA", "sig": "", "given": True, "label": "Povidone-iodine, the usual antiseptic before an injection"}
# An allergy to contrast dye or to shellfish is not one to iodine, but both are often written down as "iodine contrast", "shellfish (iodine)": a quiet line, no stop.
_DYE = re.compile(r"\b(?:contrast|dyes?|shell ?fish|seafood|shrimps?|crabs?|lobsters?|prawns?|amiodarone)\b", re.I)
_ON_THE_SKIN = re.compile(r"betadine|povidone|\bpv[pi]\b|topical|skin|prep|scrub|swab|wash|solution|antiseptic|eye ?drops?", re.I)
_ONLY_IODINE = re.compile(r"\W*(?:iodine|iodides?)\b[^,;&]*", re.I)
_FINE = re.compile(r"(?<!not )(?<!never )(?<!cannot )(?<!can't )\b(?:tolerates|ok(?:ay)? with|fine with|no (?:reaction|allergy|problems?) (?:to|with)) (?:\w+ )?(?:betadine|povidone)|\b(?:betadine|povidone)\W+(?:has been |was )?used (?:before )?without|\bdenies (?:an )?iodine allergy\W*$|\b(?:betadine|povidone[ -]iodine|iodine)\W*(?:(?:is |was )?(?:ok(?:ay)?|fine|denie[sd]|used without (?:any )?problems?))\W*$|radio-?active iodine", re.I)
_SAID_DYE = re.compile(r"\biodin\w*(?:[ -](?:based|containing|iv|ct))* (?:contrast|dye)|\b(?:contrast|dye)(?: dye)? (?:with|containing) iodine|\b(?:contrast|dye|shellfish) \(iodine", re.I)
_TAPER = re.compile(r"\b(?:then|for (?:\d+|one|two|three|a|the)|x ?\d+|after|until|taper\w*|starting)\b", re.I)
_ENDED = re.compile(r"\b(?:stop\w*|discontinu\w+|d/?c'?d?|on hold|held)\b", re.I)
_INSTEAD = re.compile(r"\b(?:swap\w*|switch\w*|chang\w+|replac\w+|instead|in place of|rather than|fail\w*)\b", re.I)
_KIND = {k: frozenset(x.strip() for x in names.split(",")) for k, names in labels.KINDS.items()}
_COUNTS = diseases.INTO_THE_EYE | {"infected cornea", "corneal ulcer"}


def given(procedures, details) -> list[dict]:
    """The drugs put into or around the eye today, as lines for cds.alerts. No drug chosen yet: only the antiseptic."""
    left, out = list(details or []), []
    injected = [r for r in done(procedures) if r["code"] in NEEDS_DRUG]
    for r in injected:                                            # two alike take the first and the second answer, as treatments.record does
        d = next((d for d in left if (d.code, d.eye) == (r["code"], r["eye"])), None)
        if d:
            left.remove(d)
            if d.drug:
                where = {"OD": ", right eye", "OS": ", left eye"}.get(r["eye"], "")
                out.append({"name": d.drug, "eye": r["eye"], "sig": "", "given": True, "label": f"{d.drug} given today{where}"})
    return out + [ANTISEPTIC] * bool(injected)


_NOT_IODINE = "; an allergy to contrast dye or shellfish is not one to povidone-iodine"


def _not_iodine(a: dict) -> bool:
    """Is this allergy one to contrast dye or shellfish ("IVP dye (iodine)", "shrimp"), and not also one to iodine itself ("iodine, shellfish")?"""
    words = a.get("said") or a.get("substance") or ""
    if _ON_THE_SKIN.search(words):
        return False
    if a.get("said"):
        return bool(_SAID_DYE.search(words))
    if re.match(r"\s*(?:iodine|iodides?)\s*[(.](?!\s*(?:(?:iv|ct|x-?ray|angio\w*|contrast) )?(?:contrast|dye))", words, re.I):              # "iodine (seafood too)"
        return False
    return bool(_DYE.search(words)) and not any(_ONLY_IODINE.fullmatch(x) and not _DYE.search(x) for x in re.split(r"[,;&.]|\band\b|\bor\b", words))


def _antiseptic(allergies: list[dict]) -> list[dict]:
    """The allergies that count for povidone-iodine: without "tolerates Betadine" and without the dye of an angiogram (its caution runs the other way)."""
    return [a for a in allergies if not _FINE.search(a.get("substance") or "") and not _FINE.search(a.get("said") or "")
            and not ("indocyanine" in (r := cds.read(a.get("substance") or "").ingredients) and "povidone iodine" not in r)]


def filled_in(lists: dict, said: str, treatment: dict, day: dt.date) -> list[str]:
    """What a label rules out for a drug that was recorded after the signature (treatment_routes.fill_treatment). said: the dictation of its visit, masked."""
    if treatment["code"] not in NEEDS_DRUG and not re.search("inject|implant", treatment["name"], re.I):
        return []
    diseases.DAY.set(day)
    allergies, problems = said_risks.not_on_chart(lists, said or "")
    line = {"name": treatment["drug"], "eye": treatment["eye"], "sig": "", "given": True, "label": f"{treatment['drug']} given on {treatment['done_on']}"}
    return [a["message"] for a in cds.alerts(lists["allergies"] + allergies, lists["problems"] + problems, [line]) if a["severity"] == "stop"]


def _todays(diagnoses, chart: list[dict]) -> list[dict]:
    """Today's diagnoses that matter for a drug put into the eye and that the problem list does not hold yet."""
    out = []
    for d in diagnoses:
        p = {"problem_id": "now" + d.code.replace(".", "") + {"OD": "r", "OS": "l", "OU": "b"}.get(d.eye, ""), "code": d.code, "description": d.description, "eye": d.eye, "status": "active", "today": True}
        if not any(p["problem_id"] == q["problem_id"] and diseases.groups(p) == diseases.groups(q) for q in out) and any(not any(g in diseases.groups(q) and diseases.eyes(p) <= diseases.eyes(q) for q in chart) for g in diseases.groups(p) & _COUNTS):
            out.append(p)
    return out


def _eyes(m: dict) -> set[str]:
    return {m["eye"]} if m.get("eye") in ("OD", "OS") else {"OD", "OS"}


_MAOI = re.compile(r"\bmaois?\b|\bmao(?:[- ]?b)?[- ]inhibitors?\b|\bmonoamine oxidase", re.I)      # nobody said which one


def _kinds(name: str) -> dict[str, set]:
    has = cds.read(name or "").ingredients
    if _MAOI.search(name or ""):
        return {"MAO inhibitor": {"MAO inhibitor"}}
    return {k: has & names for k, names in _KIND.items() if has & names}


def pairs(meds: list[dict], listed: list[dict], plan: str | None = None) -> list[dict]:
    """Prescriptions of this visit against each other and against the lines of the medication list that go on. A listed line with `when` is no line yet: he takes it, somebody said so then."""
    swaps = [cds.read(x).ingredients for x in re.split(r"[.;\n]", plan or "") if _INSTEAD.search(re.sub(r"\bno changes?\b|\bfailure\b", "", x))]      # "Swap to Lumigan": the old line is not a second drug
    new = [{**m, "n": i} for i, m in enumerate(meds) if not cds.only_stops(m.get("sig")) and _kinds(m.get("name"))]
    old = [{"name": r["name"], "eye": r.get("eye"), "med_id": str(r["med_id"]), "goes": r.get("goes") or _ENDED.search(r.get("sig") or ""), "when": r.get("when")} for r in listed if _kinds(r["name"])]
    out = []
    for a, b in [*combinations(new, 2), *((m, r) for m in new for r in old)]:
        ka, kb, where = _kinds(a["name"]), _kinds(b["name"]), f" ({b['when']}: he takes it)" if b.get("when") else " (on the medication list)" if "med_id" in b else ""
        found = [(level, why) for x, y, level, why, _ in labels.PAIRS if x in ka and y in kb or y in ka and x in kb]
        both = _eyes(a) & _eyes(b)
        steps = "n" in b and cds.read(a["name"]).ingredients == cds.read(b["name"]).ingredients and _TAPER.search(f"{a.get('sig')} {b.get('sig')}") or "n" in b and _ENDED.search(f"{a.get('sig')} {b.get('sig')}")      # one drug, less and less of it; or one that ends
        if "med_id" in b and any(x & (cds.read(a["name"]).ingredients | cds.read(b["name"]).ingredients) for x in swaps):
            steps = True
        if not found and both and not b.get("goes") and not steps:
            found = [("info", why) for k, why, _ in labels.TWICE if k in ka and k in kb][:1]
            where += "" if len(both) == 2 else ", right eye" if "OD" in both else ", left eye"
        for level, why in found:
            line = {k: a.get(k) for k in ("name", "eye", "sig")}
            other = {k: b.get(k) for k in ("name", "eye", "sig", "med_id") if k in b}
            out.append({"id": f"cds:pair:{a['name'].lower().strip()[:40]}#{a['n']}:{b.get('med_id', b.get('n'))}", "severity": level, "message": f"{a['name']} with {b['name']}{where}: {why}",
                        "bound": {"med": line, "other": other, "rules": cds.RULES_VERSION, "why": why}, "source": f"said at a visit; {cds.RULES_VERSION}" if b.get("when") else f"medication list; {cds.RULES_VERSION}" if "med_id" in b else cds.RULES_VERSION})
    return out


def _one_per_drug(alerts: list[dict]) -> list[dict]:
    """The same drug in both eyes and one allergy: one warning, not two."""
    out, seen = [], {}
    for a in alerts:
        key = (a["id"].startswith("cds:allergy:"), a["bound"]["med"]["name"], a["id"].rsplit(":", 1)[-1]) if "bound" in a else (False,)
        if key[0] and key in seen and seen[key]["bound"]["med"]["eye"] != a["bound"]["med"]["eye"]:
            first = seen[key]
            first["message"] = re.sub(r", (?:right|left) eye", ", both eyes", first["message"], count=1)
            first["bound"] = {**first["bound"], "med": {**first["bound"]["med"], "eye": "OU", "label": re.sub(r", (?:right|left) eye", ", both eyes", first["bound"]["med"]["label"])}}
            continue
        seen.setdefault(key, a)
        out.append(a)
    return out


def _years(born: dt.date, day: dt.date) -> int:
    return day.year - born.year - ((day.month, day.day) < (born.month, born.day))


def ages(meds: list[dict], born: dt.date | None, day: dt.date) -> list[dict]:
    if not born:
        return []
    return [{"id": f"cds:age:{(m['name'] or '').lower().strip()[:40]}#{i}", "severity": level, "message": f"{m['name']}: {why}",
             "bound": {"med": m, "born": str(born), "rules": cds.RULES_VERSION}, "source": f"date of birth; {cds.RULES_VERSION}"}
            for i, m in enumerate(meds) if not cds.only_stops(m.get("sig")) for kind, under, level, why, _ in labels.AGES if kind in _kinds(m["name"]) and _years(born, day) < under]


def visit(lists: dict, said: str, medications, procedures, treatments, diagnoses, plan: str | None, born: dt.date | None, day: dt.date) -> list[dict]:
    """said: the dictation, masked. plan: the note's plan, to know which lines of the medication list end today."""
    diseases.DAY.set(day)
    meds = [m.model_dump() for m in medications]
    allergies, problems = said_risks.not_on_chart(lists, said or "")
    out = cds.alerts(lists["allergies"] + allergies, lists["problems"] + problems, meds)
    into = given(procedures, treatments)
    if into:
        chart = lists["problems"] + _todays(diagnoses, lists["problems"])
        told = [p for p in problems if not any(p["group"] in diseases.groups(q) and diseases.eyes(p) <= diseases.eyes(q) for q in chart)]
        everything = lists["allergies"] + allergies
        ours = cds.alerts(everything, chart + told, [m for m in into if m != ANTISEPTIC])
        out += _one_per_drug(ours)
        for a in _antiseptic(everything):
            for x in cds.alerts([a], [], [ANTISEPTIC]):
                if x["severity"] == "stop" and _not_iodine(a):
                    x.update(severity="info", message=x["message"].split("; ")[0] + _NOT_IODINE)
                out.append(x)
        for p in chart:                                                       # "Allergic to iodine" typed on the problem list
            for x in cds.alerts([], [p], [ANTISEPTIC]):
                words = {"substance": p.get("description")}
                if _antiseptic([words]):
                    if _not_iodine(words):
                        x.update(severity="info", message=x["message"].split("; ")[0] + _NOT_IODINE)
                    out.append(x)
    # A line that this note replaces, continues or stops is not a second drug; one that shares its drug with a new line is asked about at signing (med_list.questions).
    active = lists["medications"]
    changed = med_list.changes(active, medications, plan)
    ends = {c["old"]["med_id"] for c in changed if c["old"]} | {q["row"]["med_id"] for q in med_list.questions(active, changed, plan, medications)} | {r["med_id"] for r in med_list.same(active, medications)}
    over = told_meds.stopped_now(said)                                        # "He takes selegiline." last time and "He no longer takes selegiline." today
    taken = [{**t, "med_id": f"said:{t['name'].lower()}", "when": when} for text, when in [(said, "said today"), *((words, f"said on {day_:%b} {day_.day}, {day_.year}, not checked yet") for day_, words in lists.get("unchecked") or ())]
             for t in told_meds.taken(text, active) if when == "said today" or not told_meds.one_name(t["name"]) & over]
    return out + said_risks.unread_lines(lists, said or "", meds + into) + pairs(meds, [{**r, "goes": r["med_id"] in ends} for r in active] + taken, plan) + ages(meds, born, day) + _floppy_iris(active + taken + [{**t, "med_id": f"said:{t['name'].lower()}", "when": "said today"} for t in told_meds.ever(said)], plan)


_CATARACT = re.compile(r"\bcataract (?:surgery|extraction|removal|operation)\b|\bphaco(?:emulsification)?\b|\bce ?/? ?(?:with )?iol\b|\b(?:remove|take out|operate on) (?:the |his |her )?cataracts?\b", re.I)
_NO_SURGERY = (re.compile(r"\b(?:no|not|never|declin\w*|refus\w*|without|defer\w*|after|since|s/p|status post|previous|prior|post|had|history of|underwent)\b[^,]*$", re.I),       # in front of the words, in the same part
               re.compile(r"^[^,]*\b(?:done|(?:years?|months?|weeks?) ago|last (?:year|month|week|spring|summer|fall|winter)|declined|refused|deferred|not (?:now|yet|needed|indicated))\b", re.I))      # behind them


def _surgery(plan: str | None) -> bool:
    return any(not _NO_SURGERY[0].search(x[:m.start()]) and not _NO_SURGERY[1].search(x[m.end():]) for x in re.split(r"[.;\n]", plan or "") for m in _CATARACT.finditer(x))


def _floppy_iris(takes: list[dict], plan: str | None) -> list[dict]:
    """One quiet line when the note plans cataract surgery and he takes, or once took, tamsulosin or another alpha blocker."""
    if not _surgery(plan):
        return []
    names = lambda r: " ".join([r["name"], *told_meds.one_name(r["name"])])
    r = next((r for r in takes if any(re.search(rf"\b{n}\b", names(r), re.I) for n in labels.FLOPPY_IRIS[0])), None)
    unsure = None if r else next((r for r in takes if "prostate medicine" in names(r)), None)
    if not r and not unsure:
        return []
    r, where = r or unsure, (r or unsure).get("when") or "on the medication list"
    text = f"Cataract surgery planned and {r['name']} {where}: {labels.FLOPPY_IRIS[1]}" if not unsure else f"Cataract surgery planned and {r['name'].lower()} {where}: ask which one. If it is tamsulosin or another alpha blocker, {labels.FLOPPY_IRIS[1]}"
    return [{"id": f"cds:iris:{r['med_id']}", "severity": "info", "message": text, "bound": {"med": {"name": r["name"]}, "rules": cds.RULES_VERSION}, "source": f"label; {cds.RULES_VERSION}"}]


def on_the_list(lists: dict, born: dt.date | None, day: dt.date) -> list[dict]:
    """cds.on_the_list, and what the listed medications say about each other and the patient's age: warnings on the chart."""
    listed = [{"name": r["name"], "eye": r.get("eye")} for r in lists["medications"]]
    more = [a for a in pairs(listed, []) + ages(listed, born, day) if a["severity"] == "stop"]
    return cds.on_the_list(lists["allergies"], lists["problems"], lists["medications"]) + \
        [{**a, "id": f"chart:{a['id']}", "severity": "warn", "message": "On the medication list: " + a["message"]} for a in more]
