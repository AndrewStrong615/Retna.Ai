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

from . import cds, diseases, med_list, said_risks
from . import drug_labels as labels
from .treatments import NEEDS_DRUG, done

ANTISEPTIC = {"name": "povidone-iodine", "eye": "NA", "sig": "", "given": True, "label": "Povidone-iodine, the usual antiseptic before an injection"}
# An allergy to contrast dye or to shellfish is not one to iodine, but both are often written down as "iodine contrast", "shellfish (iodine)": a quiet line, no stop.
_DYE = re.compile(r"(?=.*(?:contrast|dye|shellfish|seafood))(?:(?:iv|ct|iodine|iodinated|iodine-based|x-?ray|contrast|dyes?|media|material|agents?|shellfish|seafood)[\s()]*)+", re.I)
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


def _todays(diagnoses, chart: list[dict]) -> list[dict]:
    """Today's diagnoses that matter for a drug put into the eye and that the problem list does not hold yet."""
    out = []
    for d in diagnoses:
        p = {"problem_id": "today" + d.code.replace(".", ""), "code": d.code, "description": d.description, "eye": d.eye, "status": "active", "today": True}
        if any(not any(g in diseases.groups(q) and diseases.eyes(p) <= diseases.eyes(q) for q in chart) for g in diseases.groups(p) & _COUNTS):
            out.append(p)
    return out


def _eyes(m: dict) -> set[str]:
    return {m["eye"]} if m.get("eye") in ("OD", "OS") else {"OD", "OS"}


def _kinds(name: str) -> dict[str, set]:
    has = cds.read(name or "").ingredients
    return {k: has & names for k, names in _KIND.items() if has & names}


def pairs(meds: list[dict], listed: list[dict]) -> list[dict]:
    """Prescriptions of this visit against each other and against the lines of the medication list that go on."""
    new = [{**m, "n": i} for i, m in enumerate(meds) if not cds.only_stops(m.get("sig")) and _kinds(m.get("name"))]
    old = [{"name": r["name"], "eye": r.get("eye"), "med_id": str(r["med_id"]), "goes": r.get("goes")} for r in listed if _kinds(r["name"])]
    out = []
    for a, b in [*combinations(new, 2), *((m, r) for m in new for r in old)]:
        ka, kb, where = _kinds(a["name"]), _kinds(b["name"]), " (on the medication list)" if "med_id" in b else ""
        found = [(level, why) for x, y, level, why, _ in labels.PAIRS if x in ka and y in kb or y in ka and x in kb]
        both = _eyes(a) & _eyes(b)
        if not found and both and not b.get("goes"):
            found = [("info", why) for k, why, _ in labels.TWICE if k in ka and k in kb][:1]
            where += "" if len(both) == 2 else ", right eye" if "OD" in both else ", left eye"
        for level, why in found:
            line = {k: a.get(k) for k in ("name", "eye", "sig")}
            other = {k: b.get(k) for k in ("name", "eye", "sig", "med_id") if k in b}
            out.append({"id": f"cds:pair:{a['name'].lower().strip()[:40]}#{a['n']}:{b.get('med_id', b.get('n'))}", "severity": level, "message": f"{a['name']} with {b['name']}{where}: {why}",
                        "bound": {"med": line, "other": other, "rules": cds.RULES_VERSION, "why": why}, "source": f"medication list; {cds.RULES_VERSION}" if "med_id" in b else cds.RULES_VERSION})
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
    meds = [m.model_dump() for m in medications]
    allergies, problems = said_risks.not_on_chart(lists, said)
    out = cds.alerts(lists["allergies"] + allergies, lists["problems"] + problems, meds)
    into = given(procedures, treatments)
    if into:
        chart = lists["problems"] + _todays(diagnoses, lists["problems"])
        told = [p for p in problems if not any(p["group"] in diseases.groups(q) and diseases.eyes(p) <= diseases.eyes(q) for q in chart)]
        ours = cds.alerts(lists["allergies"] + allergies, chart + told, into)
        for a in ours:
            if a["severity"] == "stop" and a["bound"]["med"] == ANTISEPTIC and _DYE.fullmatch((a["bound"]["record"].get("substance") or "").strip()):
                a.update(severity="info", message=a["message"].split("; ")[0] + "; an allergy to contrast dye or shellfish is not one to povidone-iodine")
        out += ours
    # A line that this note replaces, continues or stops is not a second drug; one that shares its drug with a new line is asked about at signing (med_list.questions).
    active = lists["medications"]
    changed = med_list.changes(active, medications, plan)
    ends = {c["old"]["med_id"] for c in changed if c["old"]} | {q["row"]["med_id"] for q in med_list.questions(active, changed, plan, medications)} | {r["med_id"] for r in med_list.same(active, medications)}
    return out + pairs(meds, [{**r, "goes": r["med_id"] in ends} for r in active]) + ages(meds, born, day)


def on_the_list(lists: dict, born: dt.date | None, day: dt.date) -> list[dict]:
    """cds.on_the_list, and what the listed medications say about each other and the patient's age: warnings on the chart."""
    listed = [{"name": r["name"], "eye": r.get("eye")} for r in lists["medications"]]
    more = [a for a in pairs(listed, []) + ages(listed, born, day) if a["severity"] == "stop"]
    return cds.on_the_list(lists["allergies"], lists["problems"], lists["medications"]) + \
        [{**a, "id": f"chart:{a['id']}", "severity": "warn", "message": "On the medication list: " + a["message"]} for a in more]
