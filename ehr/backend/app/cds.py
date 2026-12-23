"""Clinical decision support: a few patient-specific checks, deterministic and versioned.

A prescribed drug is compared with the allergies and diseases on the chart (and with those said today, said_risks.py). What the drugs are and
what their labels say stands in drug_labels.py. An alert with severity "stop" must be acknowledged before signing: only what a label rules
out. "info" is one quiet line: a caution, or a drug that is not in the list and was therefore not checked. Kept short on purpose (alert
fatigue). DEMO RULE SET, not a licensed clinical knowledge base: a clinic deployment must replace it and record that source's version here.
Not covered: interactions between drugs, doses, the patient's age, breast feeding, and drugs that are injected at the visit.
"""
import datetime as dt
import re
from functools import lru_cache
from typing import NamedTuple

from . import drug_labels as labels

RULES_VERSION = "aetheris-demo-cds 2026-12-23a"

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

def _words(text: str) -> list[str]:
    """Lower case words; "PF" stays a word, "Bleph-10" becomes two, "sulph" is written "sulf"."""
    return re.findall(r"[a-z]+|\d+", (text or "").lower().replace("sulph", "sulf"))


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
OTHER = {" ".join(_words(x)) for x in labels.OTHER.split(",")}
_LONGEST = max(len(n.split()) for n in {*NAMES, *OTHER})
_FAMILY = {f: re.compile(rf"\b(?:{words})\b") for f, (_, words) in labels.FAMILIES.items()}
_BOTTLE = {b: re.compile(rf"\b(?:{words})\b") for b, (_, words) in labels.IN_THE_BOTTLE.items()}
_TOLERATED = re.compile(r"\b(?:tolerat|ok(?:ay)? with|fine with|can take|but not|not allergic|takes)\w*.*", re.I | re.S)       # "penicillin, tolerates Keflex"
# in many names, so sharing one of them says nothing
_COMMON = set("""drop drops eye eyes ophthalmic ointment solution suspension emulsion tablet tablets capsule capsules oral topical cream sodium acetate phosphate sulfate maleate
    hydrochloride tromethamine generic brand drug drugs medication medications medicine medicines allergy allergies allergic reaction free preservative preserved with from once twice daily
    three four times every hours both right left acid vitamin vitamins extra strength plus high dose""".split())


class Read(NamedTuple):
    ingredients: frozenset      # "Cosopt" -> dorzolamide, timolol
    families: frozenset         # a whole family was named: "sulfa drugs", "NSAIDs", a "...floxacin" that is not in the table
    harmless: bool              # artificial tears, vitamins, warm compresses
    words: frozenset


def _one_letter_off(word: str) -> frozenset:
    """"moxifloxicin": one letter wrong, missing, extra or swapped in a long name, and only one drug fits."""
    if len(word) < 7:
        return frozenset()
    near = {n for i in range(len(word) + 1) for n in (word[:i] + word[i + 1:], *(word[:i] + c + word[i:] for c in "abcdefghijklmnopqrstuvwxyz"),
                                                      *(word[:i] + c + word[i + 1:] for c in "abcdefghijklmnopqrstuvwxyz"), word[:i] + word[i + 1:i + 2] + word[i:i + 1] + word[i + 2:])}
    found = {NAMES[n] for n in near if n in NAMES and len(n) >= 7}
    return found.pop() if len(found) == 1 else frozenset()


@lru_cache(maxsize=4096)
def read(text: str) -> Read:
    words, i, ingredients, harmless, rest = _words(text), 0, set(), False, []
    while i < len(words):
        for n in range(min(_LONGEST, len(words) - i), 0, -1):
            phrase = " ".join(words[i:i + n])
            if phrase in NAMES or phrase in OTHER:
                ingredients |= NAMES.get(phrase, frozenset())
                harmless |= phrase in OTHER
                i += n
                break
        else:
            rest.append(words[i])
            i += 1
    left = " ".join(rest)
    families = {f for f, r in _FAMILY.items() if r.search(left)}
    if not families:
        for w in rest:
            ingredients |= _one_letter_off(w)
    return Read(frozenset(ingredients), frozenset(families), harmless, frozenset(w for w in words if len(w) > 3 and w not in _COMMON))


def known(drug: str) -> bool:
    r = read(drug)
    return bool(r.ingredients or r.families or r.harmless)


# A reaction that is a side effect in every word: another drug of the family is no danger then, only worth a line.
_NO_ALLERGY = re.compile(r"(?:(?:gi|stomach|gastric|upset|nausea|nauseated|nauseous|vomiting|diarrhea|diarrhoea|constipation|heartburn|insomnia|jittery|jitters|bloating|cramps|"
                         r"intolerance|and|or|with|mild|severe|just|only|issues|problems)\b\W*)+", re.I)


def allergy_match(drug: str, substance: str, reaction: str | None = None) -> tuple[str, str]:
    """("stop" | "info" | "", what the two have in common when the names do not show it)."""
    d, s, fine = read(drug), read(_TOLERATED.sub("", substance or "")), _TOLERATED.search(substance or "")
    families = lambda r: {f for x in r.ingredients for f in DRUGS[x].families} | r.families  # noqa: E731
    if fine and (families(read(fine[0])) & families(d) or read(fine[0]).ingredients & d.ingredients):
        return "", ""
    same = d.ingredients & s.ingredients
    if same:
        hidden = sorted(x for x in same if x not in (drug or "").lower())
        return "stop", f"it contains {' and '.join(hidden)}" if hidden and len(d.ingredients) > 1 else f"it is {hidden[0]}" if hidden else ""
    if d.words & s.words:
        return "stop", ""
    mild = bool(reaction and _NO_ALLERGY.fullmatch(reaction.strip()))
    if s.families & families(d):
        return "info" if mild else "stop", ""
    if not re.search(labels.NO_BAK, " ".join(_words(drug))):
        for b, r in _BOTTLE.items():
            if r.search(" ".join(_words(substance))) and any(b in DRUGS[x].bottle for x in d.ingredients):
                return "stop", f"it usually contains {labels.IN_THE_BOTTLE[b][0]}"
    level, why = "", ""
    for f in sorted(families(s) & families(d)):
        found = "info" if mild else labels.FAMILIES[f][0]
        if level != "stop":
            level, why = found, f"both are in the {f} family"
    for pair, text in labels.CAUTION:
        a, b = sorted(pair)
        if not level and (a in families(d) and b in families(s) or b in families(d) and a in families(s)):
            level, why = "info", text
    return level, why


def _matches_allergy(drug: str, substance: str) -> bool:
    return bool(allergy_match(drug, substance)[0])


# ---------- the diseases ----------

_LUNG_WORDS = r"ast?h?ma\w*|copd|emphysema|chronic (?:obstructive|bronchitis)|reactive airway\w*"
_KIDNEY = r"ckd(?:[1-5][ab]?)?|esrd|eskd|aki|dialysis|ha?emodialysis|(?:chronic |acute |end[- ]stage )?(?:kidney|renal) (?:disease|failure|insufficiency|impairment|dysfunction|injury)"
_HERPES = r"(?:herpe\w+|hsv)(?:[- ](?:simplex|type|virus|1|2|i|ii|viral|epithelial|stromal|corneal|dendritic|geographic|disciform|necrotizing|interstitial|recurrent|active|of|the|in|both|left|right))*"
# group -> (ICD-10 prefixes, words, does it concern one eye only)
DISEASES = {
    "lung": (("J45", "J44", "J43"), _LUNG_WORDS, False),
    "heart": (("R00.1", "I49.5", "I44.1", "I44.2", "I44.30", "I45.5", "I50", "I11.0", "I13.0", "I13.2", "R57.0"),
              r"(?:heart|av|a-v|a\.v\.|atrio-?ventricular|sa|s-a|sino-?atrial) ?-?block|mobitz|wenckebach|brady(?:cardi\w+)?|slow (?:heart ?beat|heart ?rate|heart|pulse)|sick sinus|sinus node dysfunction|"
              r"(?:heart|cardiac|ventricular) failure|chf|hf[pr]ef|hfmref|cardiogenic shock", False),
    "kidney": (("N18.4", "N18.5", "N18.6", "N18.9", "N17", "N19", "Z99.2", "I12.0", "I13.11", "I13.2"), _KIDNEY, False),
    "kidney, moderate": (("N18.3",), r"(?!x)x", False),
    "liver": (("K74.3", "K74.4", "K74.5", "K74.6", "K70.3", "K70.4", "K71.7", "K72", "K76.7"),
              r"cirrho\w+|(?:liver|hepatic) (?:failure|encephalopathy)|(?:severe|marked|advanced|end[- ]stage|decompensated) (?:liver|hepatic) \w+", False),
    "adrenal": (("E27.1", "E27.2", "E27.3", "E27.4"), r"addison\w*|adrenal (?:gland )?(?:insufficiency|failure|crisis)|adrenocortical insufficiency|hypoadrenalism", False),
    "salts": (("E87.1", "E87.6", "E87.2"), r"hyponatr\w+|hypokal\w+|low (?:sodium|potassium)(?! diet)|hyperchlor\w+|metabolic acidosis", False),
    "myasthenia": (("G70.0",), r"myasthen\w+", False),
    "pregnancy": (("O0", "O1", "O2", "O3", "O4", "O6", "O7", "O9A", "Z33.1", "Z34", "Z3A"), r"pregnan(?:t|cy)(?! (?:test|women|people))|(?:first|second|third|1st|2nd|3rd) trimester", False),
    "infected cornea": (("B00.52", "B00.53", "H16.06", "B60.13", "A18.52"),
                        rf"dendrit\w+(?= (?:kerat|ulcer|lesion|epithel|cornea)|\W|$)|{_HERPES} (?:kerat\w+|eye|ocular|cornea\w*|ulcer\w*|conjunctivitis|epitheli\w+)|(?:ocular|corneal|eye) (?:{_HERPES})|hsk|"
                        r"(?:fung(?:al|us)|mycotic|fusarium|aspergillus|candida\w*|mycobacteri\w+|acanthamoeba\w*) (?:kerat\w+|(?:corneal )?ulcer\w*|corneal \w+)", True),
    "infected cornea, eased": (("B00.50", "B00.51", "B00.59"), rf"{_HERPES} (?:iritis|uveitis|iridocyclitis|anterior uveitis)", True),
    "corneal ulcer": (("H16.00", "H16.01", "H16.02", "H16.03", "H16.07"), r"(?<!marginal )(?<!sterile )(?<!catarrhal )corneal ulcer\w*|(?:bacterial|infectious|microbial) keratitis", True),
    "narrow angle": (("H40.03", "H40.06", "H40.2"), r"(?:anatomic\w* )?narrow[- ]angles?|narrow (?:\w+ )?angles?|angles? (?:is |are |was |were )?(?:very )?(?:narrow|closed|occludable)|(?:acute |chronic |primary )*angle[- ]closure|"
                     r"closed[- ]angle|closed angle|pacg?|pacs|occludable", True),
    "narrow angle, eased": ((), r"(?!x)x", True),
    "iritis": (("H20.0", "H20.1", "H20.2", "H20.9", "H44.11"), r"iritis|uveitis|iridocyclitis", True),
}
LUNG = "lung"
_WORDS = {g: re.compile(rf"\b(?:{w})(?!\w)", re.I) for g, (_, w, _) in DISEASES.items()}
# Only these exact openings say it is not the patient's; every other wording warns ("Never smoker, asthma", "not well controlled asthma").
_NOT_THEIRS = re.compile(r"(?:^|[,;.:(])\s*(?:no|not|not on|not yet on|denies|no known|no history of|denies history of|family history of|no family history of|family hx of)\s+$|\bwithout\s+$", re.I)
_HAS_IT = re.compile(r"\W+(?:\w+\W+)?(?:attack|flare|exacerbation|symptom|med|inhaler|treatment|episode)", re.I)   # "no asthma attacks lately": the asthma is theirs
_RULED_OUT = re.compile(r"\W{0,3}(?:was |were |is |has been )?(?:ruled out|excluded)\b", re.I)
_FIRST_DEGREE = re.compile(r"(?:first|1st|1)[- ](?:degree|deg)\W+(?:\w+\W+)?$", re.I)
_STAGE = re.compile(r"\b(?:stage|ckd|grade)\W{0,2}(?:stage\W{0,2}|g)?([1-5]|iv|v|i{1,3}|one|two|three|four|five)[ab]?\b", re.I)
_STAGES = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
_OLD = re.compile(r"\b(?:history|hx|h/o|old|prior|previous|past|resolved|healed|inactive|quiescent|scar\w*|stromal|disciform|interstitial|endothel\w+|immune)\b", re.I)
_LIVE = re.compile(r"\b(?:active|recurr\w+|new|acute|epithelial|today|current)\b", re.I)
_OPENED = re.compile(r"\b(?:iridotom\w+|iridectom\w+|lpis?|pis?|patent|treated|pseudophak\w+|iols?|phaco\w*|(?:after|had) cataract surgery)\b", re.I)
_NOT_YET = re.compile(r"\b(?:need\w*|schedul\w+|declin\w+|plan\w*|refus\w+|recommend\w*|pending|await\w+|consider\w*|discuss\w*|will|without|no|not|never|before|closed)\b", re.I)
_SHINGLES = re.compile(r"\b(?:zoster|vzv|hzo|shingles)\b", re.I)


def said_in(words: str) -> list[tuple[str, int, int]]:
    """[(group, start, end)] for every disease these words name, denied or not."""
    out, stages, text = [], [int(x) if x.isdigit() else _STAGES[x.lower()] for x in _STAGE.findall(words)], words.lower()
    old, opened = bool(_OLD.search(words)) and not _LIVE.search(words), bool(_OPENED.search(words)) and not _NOT_YET.search(words)
    shingles = "simplex" not in text and bool(_SHINGLES.search(words))
    for g, r in _WORDS.items():
        for m in r.finditer(words):
            here = g
            if g == "heart" and _FIRST_DEGREE.search(words[max(0, m.start() - 30):m.start()]) and "block" in m[0].lower():
                continue                                                      # the labels start at the second degree
            if g == "kidney" and re.search(r"ckd|kidney|renal", m[0], re.I) and not re.search(r"failure|end.stage|injury", m[0], re.I):
                mild = re.search(r"\bmild\b", words[max(0, m.start() - 12):m.start()], re.I)
                here = "kidney" if max(stages, default=0) > 3 and "through" not in text else "kidney, moderate" if 3 in stages or "through" in text else "" if stages or mild else g
            if g == "infected cornea" and shingles:
                continue                                                      # shingles of the eye is treated with steroid drops
            if g == "infected cornea" and re.search(r"herpe|hsv|hsk|dendr", m[0], re.I) and old:
                here = "infected cornea, eased"
            if g == "narrow angle" and opened:
                here = "narrow angle, eased"
            if here:
                out.append((here, m.start(), m.end()))
    return out


@lru_cache(maxsize=4096)
def _groups(code: str, words: str) -> frozenset:
    found = {g for g, (prefixes, _, _) in DISEASES.items() if prefixes and code.startswith(prefixes)}
    if not code.startswith(("Z80", "Z81", "Z82", "Z83", "Z84")):              # a code for the family's diseases
        for g, a, b in said_in(words):
            if _RULED_OUT.match(words, b) or _NOT_THEIRS.search(words[max(0, a - 60):a]) and not _HAS_IT.match(words, b):
                continue
            found.add(g)
    # what the words say more exactly than the code: "Anatomical narrow angle, LPI done", "History of herpes keratitis", "CKD stage 2"
    for g in ("infected cornea", "narrow angle"):
        if {g, g + ", eased"} <= found and any(x == g + ", eased" for x, *_ in said_in(words)) and not any(x == g for x, *_ in said_in(words)):
            found.discard(g)
    return frozenset(found)


def has(p: dict, group: str) -> bool:
    """Is this active problem one of these diseases? By its code or by its words: staff may type a problem without a code."""
    return group in groups(p)


def groups(p: dict) -> frozenset:
    if p.get("status", "active") != "active":
        return frozenset()
    return frozenset([p["group"]]) if p.get("group") else _groups((p.get("code") or "").upper(), p.get("description") or "")


def _disease_risk(m: dict, p: dict) -> tuple[str, str]:
    """("stop" | "info" | "", why) for one medication line and one problem."""
    has_, found = groups(p), []
    if not has_:
        return "", ""
    classes = {c for x in read(m["name"]).ingredients for c in DRUGS[x].risks}
    elsewhere = {m.get("eye"), p.get("eye")} == {"OD", "OS"}                    # the other eye's narrow angle or ulcer
    for c, g, level, why, _ in labels.RISKS:
        if c in classes and g in has_ and not (elsewhere and DISEASES[g][2]) and (level, why) not in found:
            found.append((level, why))
    stops = [w for lv, w in found if lv == "stop"]
    return ("stop", "; ".join(stops)) if stops else ("info", "; ".join(w for _, w in found)) if found else ("", "")


# A line that only takes the drug away needs no warning. Whole wording: "stop after one week" still starts it.
_ONLY_STOPS = re.compile(r"\W*(?:please )?(?:stop|discontinue|d/c|hold)(?: (?:it|this|using|taking|now|today|completely|the|drops?|in|both|right|left|eyes?|od|os|ou))*\W*", re.I)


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
    """meds: drafts from this visit ({"name", "eye", "sig"}). Returns [{id, severity, message, source}]."""
    out = []
    seen: dict[str, int] = {}
    for m in meds:
        name = m["name"]
        # Identity of a medication line = its drug name + its occurrence among same-named lines (#1, #2): two lines of
        # the same drug are two lines (a reorder renumbers and asks again, never silently moves a confirmation).
        key = name.lower().strip()[:40]
        seen[key] = n = seen.get(key, 0) + 1
        sig = str(m.get("sig") or "")
        if _ONLY_STOPS.fullmatch(sig):
            continue
        stopping = re.match(r"\W*(?:stop|discontinue|hold)\b", sig, re.I)
        for a in allergies:
            level, why = allergy_match(name, a["substance"], a.get("reaction"))
            if not level or a.get("said") and stopping:       # "a rash from brimonidine, stop it": nothing to warn about
                continue
            # Identity of an alert = type + medication line + the SOURCE RECORD (allergy_id), so two allergy
            # records that hit the same drug are two alerts. `bound` is everything the physician reviewed: the
            # whole medication line, the allergy record's content and the rule version.
            out.append({"id": f"cds:allergy:{key}#{n}:{_rid(a, 'allergy_id', a['substance'])}", "severity": level,
                        "bound": {"med": m, "record": {k: a.get(k) for k in ("substance", "reaction", "severity")},
                                  "rules": RULES_VERSION},
                        "message": (f"{name}: allergy to {a['substance']} said today, not on the chart (\u201c{a['said']}\u201d)" if a.get("said") else
                                    f"{name}: documented allergy to {a['substance']}" + (f" ({a['reaction']})" if a.get("reaction") else "")) + (f"; {why}" if why else ""),
                        "source": f"today's dictation; {RULES_VERSION}" if a.get("said") else f"allergy list, recorded {str(a['recorded_at'])[:10]}; {RULES_VERSION}"})
        for p in problems:
            level, why = _disease_risk(m, p)
            if not level or p.get("said") and stopping:
                continue
            out.append({"id": f"cds:disease:{key}#{n}:{_rid(p, 'problem_id', p.get('code'))}", "severity": level,
                        "bound": {"med": m, "record": {k: p.get(k) for k in ("code", "description", "eye", "status")},
                                  "rules": RULES_VERSION, "why": why},
                        "message": f"{name} with {p['description']}: {why}" + (f" (said today: \u201c{p['said']}\u201d; not on the problem list)" if p.get("said") else ""),
                        "source": f"today's dictation; {RULES_VERSION}" if p.get("said") else f"problem list; {RULES_VERSION}"})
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
