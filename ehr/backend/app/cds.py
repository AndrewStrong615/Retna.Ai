"""Clinical decision support: a few patient-specific checks, deterministic and versioned.

A prescribed drug is compared with the allergies and diseases on the chart (and with those said today, said_risks.py). What the drugs are and
what their labels say stands in drug_labels.py. An alert with severity "stop" must be acknowledged before signing: only what a label rules
out. "info" is one quiet line: a caution, or a drug that is not in the list and was therefore not checked. Kept short on purpose (alert
fatigue). DEMO RULE SET, not a licensed clinical knowledge base: a clinic deployment must replace it and record that source's version here.
drug_check.py is the entry for a visit: it adds the drugs given at the visit, a few drug pairs and one age limit.
Not covered: every other interaction between drugs, doses, and breast feeding.
"""
import datetime as dt
import re
from functools import lru_cache
from typing import NamedTuple

from . import diseases
from . import drug_labels as labels
from . import spelling

RULES_VERSION = "aetheris-demo-cds 2026-12-24a"

# Brand -> generic ingredients, read by the medication list (med_list.py) only; the checks below read drug_labels.py, which holds more.
BRANDS = {
    "diamox": "acetazolamide", "neptazane": "methazolamide", "trusopt": "dorzolamide", "azopt": "brinzolamide", "cosopt": "dorzolamide timolol",
    "simbrinza": "brinzolamide brimonidine", "bleph": "sulfacetamide", "timoptic": "timolol", "betimol": "timolol", "istalol": "timolol",
    "combigan": "brimonidine timolol", "alphagan": "brimonidine", "betoptic": "betaxolol", "betagan": "levobunolol", "vigamox": "moxifloxacin",
    "moxeza": "moxifloxacin", "ocuflox": "ofloxacin", "ciloxan": "ciprofloxacin", "zymar": "gatifloxacin", "zymaxid": "gatifloxacin",
    "besivance": "besifloxacin", "augmentin": "amoxicillin", "xalatan": "latanoprost", "lumigan": "bimatoprost", "travatan": "travoprost",
    "rhopressa": "netarsudil", "pred forte": "prednisolone", "durezol": "difluprednate", "lotemax": "loteprednol",
    "tobradex": "tobramycin dexamethasone", "polytrim": "polymyxin trimethoprim", "rocklatan": "netarsudil latanoprost", "vyzulta": "latanoprost",
    "maxitrol": "neomycin polymyxin dexamethasone", "zylet": "loteprednol tobramycin", "levaquin": "levofloxacin", "ocupress": "carteolol",
    "keflex": "cephalexin", "advil": "ibuprofen", "motrin": "ibuprofen", "aleve": "naproxen", "acular": "ketorolac", "prolensa": "bromfenac", "ilevro": "nepafenac", "nevanac": "nepafenac", "bromsite": "bromfenac",
    "restasis": "cyclosporine", "cequa": "cyclosporine", "verkazia": "cyclosporine", "vevye": "cyclosporine", "valtrex": "valacyclovir", "xiidra": "lifitegrast",
}

# ---------- reading a drug name or an allergy as somebody typed it ----------

_TABLET = re.compile(r"\b(?:tablets?|tabs?|capsules?|caps|pills?|oral(?:ly)?|po|by mouth|levaquin|avelox|toradol|sprix|\d+ ?(?:mg|g|gm|gram)s?(?! ?/ ?ml)|ds)\b", re.I)


def _words(text: str) -> list[str]:
    """Lower case words; "PF" stays a word, "Bleph-10" becomes two, "sulph" is written "sulf"."""
    return re.findall(r"[a-z]+|\d+", (text or "").lower().replace("sulph", "sulf").replace("\u03b2", "beta "))


class Drug(NamedTuple):
    families: frozenset
    risks: frozenset
    bottle: frozenset
    label: str


def _table() -> tuple[dict[str, Drug], dict[str, frozenset]]:
    """(ingredient -> what its line says, every name -> its ingredients)."""
    drugs, names = {}, {}
    parts = lambda x: [y.strip() for y in x.split(",") if y.strip()]  # noqa: E731
    for line in labels.DRUGS.strip().splitlines():
        generic, brands, family, risks, bottle, label = (x.strip() for x in line.split("|"))
        first = parts(generic)[0]
        drugs[first] = Drug(frozenset(parts(family)), frozenset(parts(risks)), frozenset(parts(bottle)), label)
        for n in parts(generic) + parts(brands):
            names[" ".join(_words(n))] = frozenset([first])
    for line in labels.COMBINED.strip().splitlines():
        brand, holds = line.split(" = ")
        names[brand] = frozenset(x.strip() for x in holds.split("+"))
    return drugs, names


DRUGS, NAMES = _table()
NOT_COMPARED = {x.strip() for x in labels.NOT_COMPARED.split(",")}
OTHER = {" ".join(_words(x)) for x in labels.OTHER.split(",")}
_LONGEST = max(len(n.split()) for n in {*NAMES, *OTHER})
_FAMILY = {f: re.compile(rf"\b(?:{'|'.join([words, *labels.RELATED.get(f, ())])})\b") for f, (_, words) in labels.FAMILIES.items()}
_BOTTLE = {b: re.compile(rf"\b(?:{words})\b") for b, (_, words) in labels.IN_THE_BOTTLE.items()}
# in many names, so sharing one of them says nothing
_COMMON = set("""drop drops eye eyes ophthalmic ointment solution suspension emulsion tablet tablets capsule capsules oral topical cream sodium acetate phosphate sulfate maleate
    hydrochloride tromethamine tartrate fumarate bromide nitrate chloride potassium citrate monohydrate forte release extended injection patch ophth soln gtts generic brand drug drugs medication medications medicine medicines allergy allergies allergic reaction free preservative preserved with from once twice daily
    three four times every hours both right left acid vitamin vitamins extra strength plus high dose""".split())


_TOO_WIDE = {"vitamin", "vitamins", "multivitamin", "patch", "eye patch", "shield", "eye shield", "saline", "tears"}


class Read(NamedTuple):
    ingredients: frozenset      # "Cosopt" -> dorzolamide, timolol
    families: frozenset         # a whole family was named: "sulfa drugs", "NSAIDs", a "...floxacin" that is not in the table
    others: frozenset           # artificial tears, vitamins, warm compresses
    unknown: frozenset          # words that are in no list


@lru_cache(maxsize=4096)
def _one_letter_off(word: str) -> frozenset:
    """"moxifloxicin": one letter wrong, missing, extra or swapped in a long name, and only one drug fits."""
    if not 6 < len(word) < 25:
        return frozenset()
    near = {n for i in range(len(word) + 1) for n in (word[:i] + word[i + 1:], *(word[:i] + c + word[i:] for c in "abcdefghijklmnopqrstuvwxyz"),
                                                      *(word[:i] + c + word[i + 1:] for c in "abcdefghijklmnopqrstuvwxyz"), word[:i] + word[i + 1:i + 2] + word[i:i + 1] + word[i + 2:])}
    found = {NAMES[n] for n in near if n in NAMES and len(n) >= 7}
    return found.pop() if len(found) == 1 else frozenset()


@lru_cache(maxsize=4096)
def read(text: str) -> Read:
    words, i, ingredients, others, rest = _words(text), 0, set(), set(), []
    while i < len(words):
        for n in range(min(_LONGEST, len(words) - i), 0, -1):
            phrase = " ".join(words[i:i + n])
            if phrase in NAMES or phrase in OTHER:
                ingredients |= NAMES.get(phrase, frozenset())
                others |= {phrase} & OTHER
                i += n
                break
        else:
            rest.append(words[i])
            i += 1
    left = " ".join(rest)
    families = {f for f, r in _FAMILY.items() if r.search(left)}
    if not families:
        for w in rest:
            near = _one_letter_off(w)
            ingredients |= near
            rest = [x for x in rest if x != w] if near else rest
    return Read(frozenset(ingredients), frozenset(families), frozenset(others), frozenset(w for w in rest if len(w) > 3 and w not in _COMMON and not any(r.search(w) for r in _FAMILY.values())))


def known(drug: str) -> bool:
    """Is every drug of this line in the table? "timolol / Zyxadrine" is not."""
    r = read(drug)
    parts = [read(x) for x in re.split(r"\s*(?:[/+&]|\band\b|(?<=[a-z]{4})-(?=[a-z]{4}))\s*", drug.lower())]
    return bool(r.ingredients or r.families or r.others) and not any(len(w) > 5 for x in parts if not (x.ingredients or x.families or x.others) for w in x.unknown)


_TOLERATED = re.compile(r"\b(?:tolerates|tolerated|tolerating|ok(?:ay)? with|fine with|can take|(?:is |was )?not allergic to|(?:denies|no|no known) (?:known )?allerg(?:y|ies) to|denies|without (?:any )?(?:problems?|issues?|reactions?)|ruled out|was not confirmed)\b", re.I)
_NONE_TO = re.compile(r"^\W*(?:no|denies) (?:known )?(?:(?!except|but|besides|other)[\w-]+(?: or | and |/| )){1,5}allerg(?:y|ies)\W*$", re.I)      # "no iodine or latex allergy"
_REACTED = r"\b(?:rash\w*|hives|swell\w*|swollen|anaphyla\w*|blister\w*|reaction|itch\w*|burn\w*|redness|inflam\w*|allerg\w*)\b"
_BADLY = re.compile(r"\b(?:not|never|cannot|can'?t|couldn'?t|didn'?t|doesn'?t|unable|poorly|badly|barely|hardly)\b(?! allergic)", re.I)


def _as_typed(substance: str) -> tuple[Read, Read]:
    """(what the patient reacts to, what the same line says is fine): "penicillin, tolerates Keflex", "cannot tolerate timolol"."""
    bad, fine = [], []
    for part in re.split(r"[,;.()\n]|\bbut\b|\b(?=tolerates\b)(?<!not )", substance or "", flags=re.I):
        ok = None if _BADLY.search(part) else _TOLERATED.search(part) or _NONE_TO.search(part)
        before, after = (part[:ok.start()], part[ok.end():]) if ok else ("", "")
        if ok and (re.match(r"\s*(?:at first|once|before|until|initially|for a while)\b", after, re.I) or re.match("tolera", ok[0], re.I) and re.search(r"\bthen\b", after, re.I)
                   or re.match("den|without", ok[0], re.I) and re.search("[a-z]", after, re.I) and re.search(_REACTED, before, re.I)):
            ok = None                                                         # "Betadine rash denies anaphylaxis", "tolerated once, then blistered"
        if ok and read(before).ingredients and re.search(r"(?:with|tolerates|take|to|denies)$", ok[0], re.I) and re.search(r"[a-z]", re.sub(r"\b(?:well|now|it|this|fine)\b", "", after, flags=re.I), re.I):
            bad.append(before)                                                # "Betadine: can take oral iodine", "Dex - tolerates pred": only what is named behind it is fine
            fine.append(after)
            continue
        (fine if ok else bad).append(part)
    return read(" , ".join(bad)), read(" , ".join(fine))


# A reaction that is a side effect in every word, at least one of them by name: the rest of the family is no danger then, only worth a line.
_UPSET = r"(?:gi|g\.i\.|stomach|gastric|abdominal|tummy)\W+(?:upset|pain|ache|cramps|issues|problems|distress|intolerance)|upset (?:stomach|gi)|stomachache|n ?[/&] ?v(?:/d)?|(?:acid )?reflux|nausea|nauseated|nauseous|vomiting|diarrh?o?ea|constipation|heartburn|indigestion|insomnia|jitter(?:y|s)|bloating"
_NO_ALLERGY = re.compile(rf"(?:(?:{_UPSET}|and|or|with|mild|just|only)\b\W*)*(?:{_UPSET})\b\W*(?:(?:{_UPSET}|and|or|with|mild|just|only)\b\W*)*", re.I)


def _families(r: Read) -> set:
    return {f for x in r.ingredients for f in DRUGS[x].families} | r.families


@lru_cache(maxsize=8192)
def allergy_match(drug: str, substance: str, reaction: str | None = None, severity: str | None = None) -> tuple[str, str]:
    """("stop" | "info" | "", what the two have in common when the names do not show it). A misspelled allergy counts as what it may mean, and the line says so (spelling.py)."""
    level, why = found = _allergy_match(drug, substance, reaction, severity)
    for text, swaps in spelling.variants(substance):
        mine = [(name, *how) for name, how in swaps.items() if _allergy_match(drug, name)[0]]      # not a misspelled reaction beside it
        more, other = _allergy_match(drug, text, reaction, severity) if mine else ("", "")
        if more == "stop" and level != "stop" or more and (level, why) == found:
            level, why = more, "; ".join([*([other] if other else []), *(f"\u201c{w}\u201d is read as {name}" if sure else f"\u201c{w}\u201d may mean {name}, please check" for name, w, sure in mine)])
    return level, why


@lru_cache(maxsize=8192)
def unread(substance: str) -> bool:
    """An entry of the allergy list in which a part compares with nothing because one of its words is none we know: "flubbox", "flubbox; penicillin"."""
    parts = [x for x in re.split(r"[;,/&+\n]|\band\b", re.sub(r"\([^)]*\)?|[-\u2013:] .*", " ", substance or "", flags=re.S)) if x.strip()]
    return any(not ((r := _as_typed(x)[0]).ingredients or r.families or spelling.variants(x)) and spelling.unreadable(x) for x in parts)


_RELATED = {w for names in labels.RELATED.values() for w in names}


def _allergy_match(drug: str, substance: str, reaction: str | None = None, severity: str | None = None) -> tuple[str, str]:
    d, (s, fine) = read(drug or ""), _as_typed(substance)
    ours, theirs = _families(d), _families(s)
    same = d.ingredients & s.ingredients
    if not same and any(x.startswith(f"{y} ") for x in d.ingredients for y in s.ingredients):
        return "stop", ""                                                     # "dexamethasone (itching), tolerates prednisone" and a dexamethasone implant
    if not same and (_families(fine) & ours or fine.ingredients & d.ingredients):
        return "", ""
    if same:
        hidden = sorted(x for x in same if x not in (drug or "").lower() and x not in " ".join(_words(drug)))
        return "stop", f"it contains {' and '.join(hidden)}" if hidden and len(d.ingredients) > 1 else f"it is {hidden[0]}" if hidden else ""
    if d.unknown & s.unknown or (d.others & s.others) - _TOO_WIDE:
        return "stop", ""
    if not (d.ingredients or s.ingredients or d.others or s.others or s.families) and f" {' '.join(_words(re.sub(r'[(:].*', '', substance or '')))} " in f" {' '.join(_words(drug))} " and len(re.sub(r"\W", "", substance or "")) > 2:
        return "stop", ""                                                     # a drug that is not in the table, named the same: "5-FU", "tPA"
    typed = re.search(r"\(([^)]*)\)?|[-\u2013:] ([^,;]*)$", substance or "")                # "aspirin (GI upset)", "aspirin - nausea"
    said = str(reaction or "") or (typed and (typed[1] or typed[2])) or ""
    mild = bool(_NO_ALLERGY.fullmatch(said.strip())) and (severity or "").lower() != "severe"
    if s.families & ours:
        one, other = ({labels.GENERIC.get(w, w) for w in _words(x)} for x in (drug, substance))
        if one & other & _RELATED:                                             # the very drug, or its other name
            return "stop", ""
        # Bystolic counts as metoprolol does, "beta blockers", also with a name behind it, more
        alone = all(labels.FAMILIES[f][0] == "info" and not re.search(rf"\b(?:{labels.FAMILIES[f][1]})\b", " ".join(_words(substance))) for f in s.families & ours)
        return "info" if mild or alone else "stop", ""
    if not re.search(labels.NO_BAK, " ".join(_words(drug))):
        for b, r in _BOTTLE.items():
            if r.search(" ".join(_words(substance))) and any(b in DRUGS[x].bottle for x in d.ingredients):
                return "stop", f"it usually contains {labels.IN_THE_BOTTLE[b][0]}"
    level, why = "", ""
    for f in sorted(theirs & ours):
        if level != "stop":
            level, why = "info" if mild else labels.FAMILIES[f][0], f"both are in the {f} family"
    for pair, text in labels.CAUTION:
        a, b = sorted(pair)
        if not level and (a in ours and b in theirs or b in ours and a in theirs):
            level, why = "info", text
    return level, why


has = diseases.has


def _matches_allergy(drug: str, substance: str) -> bool:
    return bool(allergy_match(drug, substance)[0])


# ---------- the diseases (diseases.py) ----------

def _disease_risk(m: dict, p: dict, problems: list[dict]) -> tuple[str, str]:
    """("stop" | "info" | "", why) for one medication line and one line of the problem list."""
    here, found = diseases.groups(p), []
    if not here:
        return "", ""
    name = m.get("name") or ""
    classes = {c for x in read(name).ingredients for c in DRUGS[x].risks}
    if m.get("given"):                                                        # the few drops of methotrexate put into an eye do not reach the kidneys
        classes = classes - {"methotrexate"}
    else:
        classes = {c for c in classes if not c.startswith("injected ")}       # Kenalog is also a cream and a shot in the arm
    drug_eye = {"OD": {"OD"}, "OS": {"OS"}}.get(m.get("eye"), {"OD", "OS"})
    elsewhere = m.get("eye") in ("OD", "OS") and not drug_eye & diseases.eyes(p)                    # the other eye's narrow angle or ulcer
    if "kidney, unstaged" in here and any(g.startswith("kidney") and g != "kidney, unstaged" for q in problems for g in diseases.groups(q)):
        here = here - {"kidney, unstaged"}                                    # another line of the list says the stage
    if "narrow angle" in here and classes & {"dilating"} and not p.get("said"):          # what was said today was compared with the chart before
        done = [q for q in problems if diseases.opened(q.get("description") or "") is not None or str(q.get("code") or "").startswith("Z96.1")]
        if drug_eye & diseases.eyes(p) <= {e for q in done if q is not p and q.get("status", "active") == "active" for e in diseases.eyes(q)}:
            here = here - {"narrow angle"} | {"narrow angle, eased"}          # an iridotomy, or the lens is out, on a line of its own
    for c, g, level, why, _ in labels.RISKS:
        tablet_only = c.startswith("oral ")
        if (c in classes or tablet_only and c[5:] in classes and _TABLET.search(name)) and g in here and not (elsewhere and diseases.DISEASES[g][3]) and (level, why) not in found:
            found.append((level, why.replace("steroid drops", "steroids") if m.get("given") else why))
    stops = [w for lv, w in found if lv == "stop"]
    return ("stop", "; ".join(stops)) if stops else ("info", "; ".join(w for _, w in found)) if found else ("", "")


# A line that only takes the drug away needs no warning. Whole wording: "stop after one week" still starts it.
_ONLY_STOPS = re.compile(r"\W*(?:please )?(?:stop(?:ped)?|discontinued?|d/?c'?d?|hold|held)(?: (?:it|this|using|taking|now|today|immediately|completely|for now|the|drops?|in|both|right|left|eyes?|od|os|ou|permanently))*(?: (?:due to|because of) [^,;.]*)?\W*", re.I)


_ALLERGY = r"\b(?:allerg(?:y|ies|ic)|(?<!contrast )(?<!light )(?:hyper)?sensitivity|intolerance)"        # on the problem list: "Allergic to iodine", "Betadine sensitivity"
_said_in = lambda r: "in a note for the next visit" if r.get("in_note") else "today"      # noqa: E731   # app/next_time.py
_said_by = lambda r: "note for the next visit" if r.get("in_note") else "today's dictation"      # noqa: E731
_WHOSE = "; probably a relative's"        # said_risks._relative


def _meant(a: dict) -> str:
    return a["substance"] + (f" (written \u201c{a['written']}\u201d{', please check what is meant' if a.get('unsure') else ''})" if a.get("written") else "")


def _from_old(row) -> str:
    return "from the old system, " if row.get("source") == "old system" else ""      # brought along by bring_over.py: nobody here has asked the patient yet


def only_stops(sig: str | None) -> bool:
    return bool(_ONLY_STOPS.fullmatch(sig or ""))


def _rid(rec: dict, col: str, fallback) -> str:
    """Short stable id of the chart record behind an alert (its primary key; no patient data)."""
    return str(rec.get(col) or fallback or "-").replace("-", "")[:12]


def on_the_list(allergies: list[dict], problems: list[dict], medications: list[dict]) -> list[dict]:
    """The same checks for what the patient already takes: an allergy or asthma recorded after the drug was started. A warning on the
    chart, never a stop: nothing is being prescribed."""
    return [{**a, "id": f"chart:{a['id']}", "severity": "warn", "message": "On the medication list: " + a["message"]}
            for a in alerts(allergies, problems, [{"name": m["name"], "eye": m.get("eye")} for m in medications]) if a["severity"] == "stop"]


def alerts(allergies: list[dict], problems: list[dict], meds: list[dict], recalls: list[dict] | None = None,
           today: dt.date | None = None) -> list[dict]:
    """meds: drafts from this visit ({"name", "eye", "sig"}), or drugs given at it (also "given" and "label", drug_check.given). Returns [{id, severity, message, source}]."""
    out = []
    # an allergy that somebody wrote on the problem list: "Z88.2 Allergy status to sulfonamides", "Sulfa allergy"
    allergies = [*allergies, *({"allergy_id": p.get("problem_id"), "substance": re.sub(rf"{_ALLERGY}(?: status)?(?: to)?\b", "", p["description"], flags=re.I).strip(), "listed": True} for p in problems
                               if p.get("status", "active") == "active" and re.search(rf"{_ALLERGY}\b", p.get("description") or "", re.I) and not re.search(r"\b(?:no|denies|family)\b", p["description"], re.I))]
    seen: dict[str, int] = {}
    for m in meds:
        name = m.get("name") or ""
        # Identity of a medication line = its drug name + its occurrence among same-named lines (#1, #2): two lines of
        # the same drug are two lines (a reorder renumbers and asks again, never silently moves a confirmation).
        given, shown = m.get("given"), m.get("label") or name
        key = ("given:" if given else "") + name.lower().strip()[:40]
        seen[key] = n = seen.get(key, 0) + 1
        sig = str(m.get("sig") or "")
        if only_stops(sig):
            continue
        stopping = re.match(r"\W*(?:stop|discontinue|hold)\b", sig, re.I) and not re.search(r"\b(?:then|restart|resume|until|for \d+)\b", sig, re.I)
        for a in allergies:
            level, why = allergy_match(name + " injection" * bool(given), a["substance"], a.get("reaction"), a.get("severity"))
            level = "info" if level and a.get("kin") else level
            if not level or a.get("said") and stopping:       # "a rash from brimonidine, stop it": nothing to warn about
                continue
            # Identity of an alert = type + medication line + the SOURCE RECORD (allergy_id), so two allergy
            # records that hit the same drug are two alerts. `bound` is everything the physician reviewed: the
            # whole medication line, the allergy record's content and the rule version.
            out.append({"id": f"cds:allergy:{key}#{n}:{_rid(a, 'allergy_id', a['substance'])}", "severity": level,
                        "bound": {"med": m, "record": {k: a.get(k) for k in ("substance", "reaction", "severity")},
                                  "rules": RULES_VERSION},
                        "message": (f"{shown}: allergy to {_meant(a)} said {_said_in(a)}, not on the chart (\u201c{a['said']}\u201d{_WHOSE if a.get('kin') else ''})" if a.get("said") else
                                    f"{shown}: documented allergy to {a['substance']}" + (f" ({a['reaction']})" if a.get("reaction") else "")) + (f"; {why}" if why else ""),
                        "source": f"{_said_by(a)}; {RULES_VERSION}" if a.get("said") else f"problem list; {RULES_VERSION}" if a.get("listed") else f"allergy list, {_from_old(a)}recorded {str(a.get('recorded_at'))[:10]}; {RULES_VERSION}"})
        for p in problems:
            level, why = _disease_risk(m, p, problems)
            level = "info" if level and p.get("kin") else level
            if not level or p.get("said") and stopping:
                continue
            out.append({"id": f"cds:disease:{key}#{n}:{_rid(p, 'problem_id', p.get('code'))}", "severity": level,
                        "bound": {"med": m, "record": {k: p.get(k) for k in ("code", "description", "eye", "status")},
                                  "rules": RULES_VERSION, "why": why},
                        "message": f"{shown} with {p.get('description') or p.get('code')}: {why}" + (f" (said {_said_in(p)}: \u201c{p['said']}\u201d{_WHOSE if p.get('kin') else '; not on the problem list'})" if p.get("said") else ""),
                        "source": f"{_said_by(p)}; {RULES_VERSION}" if p.get("said") else f"today's diagnoses; {RULES_VERSION}" if p.get("today") else f"problem list, {_from_old(p)}{RULES_VERSION}" if _from_old(p) else f"problem list; {RULES_VERSION}"})
        only = sorted(read(name).ingredients & NOT_COMPARED)
        if only and any(diseases.groups(p) - diseases.INTO_THE_EYE for p in problems):
            out.append({"id": f"cds:allergies-only:{key}#{n}", "severity": "info", "message": f"{name}: checked for allergies only, not against the problem list.", "source": RULES_VERSION})
        if name.strip() and not known(name):       # silence would look like "checked and fine"
            out.append({"id": f"cds:unknown:{key}#{n}", "severity": "info", "message": f"Not checked for allergies and diseases: \u201c{name}\u201d is not in the drug list.",
                        "source": RULES_VERSION})
    today = today or dt.date.today()
    for r in recalls or []:
        if r["status"] == "due" and r["due_on"] < today:
            out.append({"id": f"cds:recall:{r['recall_id']}", "severity": "info",
                        "message": f"follow-up was due {r['due_on']} ({r.get('reason') or 'follow-up'})",
                        "source": f"recalls; {RULES_VERSION}"})
    return out
