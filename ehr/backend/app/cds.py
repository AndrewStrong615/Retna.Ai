"""Clinical decision support: a few patient-specific checks, deterministic and versioned.

Shown to the physician on the visit screen; an alert with severity "stop" must be acknowledged before
signing. Kept short on purpose (alert fatigue). DEMO RULE SET: written for this scaffold from common
ophthalmic teaching points, not a maintained clinical knowledge base; a clinic deployment must replace it
with a licensed, updated source (e.g. a drug-interaction database) and record that source's version here.
"""
import datetime as dt
import re

RULES_VERSION = "aetheris-demo-cds 2026-12-22c"

# Allergy class -> drug name fragments that belong to it (lower case).
ALLERGY_CLASSES = {
    "sulfa": ["sulfa", "bactrim", "septra", "acetazolamide", "methazolamide", "dorzolamide", "brinzolamide", "sulfacetamide"],
    "penicillin": ["penicillin", "amoxicillin", "ampicillin", "dicloxacillin"],
    "fluoroquinolone": ["moxifloxacin", "ofloxacin", "ciprofloxacin", "gatifloxacin", "besifloxacin"],
    "cephalosporin": ["cephalexin", "cefazolin", "cefuroxime", "ceftriaxone", "ceftazidime", "cefdinir"],
    "nsaid": ["ketorolac", "bromfenac", "nepafenac", "diclofenac", "ibuprofen", "naproxen", "indomethacin"],
    "beta blocker": ["timolol", "betaxolol", "levobunolol", "carteolol"],
}
# Brand -> generic ingredients, so "Diamox" meets a sulfa allergy and "moxifloxacin" meets an allergy recorded as "Vigamox".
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
LUNG = ("J45", "J44", "J43")   # asthma, COPD, emphysema
_LUNG_WORDS = re.compile(r"\b(?:ast?h?ma\w*|copd|emphysema|chronic (?:obstructive|bronchitis)|reactive airway\w*)\b", re.I)
# Only these exact openings say it is not the patient's; every other wording warns ("Never smoker, asthma", "not well controlled asthma").
_NOT_THEIRS = re.compile(r"(?:^|[,;.:(])\s*(?:no|denies|without|no known|no history of|denies history of|family history of|no family history of|family hx of)\s+$", re.I)
_HAS_IT = re.compile(r"\W+(?:\w+\W+)?(?:attack|flare|exacerbation|symptom|med|inhaler|treatment|episode)", re.I)   # "no asthma attacks lately": the asthma is theirs
# Drug fragment -> (ICD-10 prefixes of problems it is risky with, reason).
DRUG_DISEASE = {
    "timolol": (LUNG, "non-selective beta blocker drops can cause bronchospasm in asthma/COPD"),
    "levobunolol": (LUNG, "non-selective beta blocker drops can cause bronchospasm in asthma/COPD"),
    "carteolol": (LUNG, "non-selective beta blocker drops can cause bronchospasm in asthma/COPD"),
}


def _rid(rec: dict, col: str, fallback) -> str:
    """Short stable id of the chart record behind an alert (its primary key; no patient data)."""
    return str(rec.get(col) or fallback or "-").replace("-", "")[:12]


def _with_generic(drug: str) -> str:
    d = drug.lower().replace("-", " ")
    return " ".join([d, *(g for b, g in BRANDS.items() if re.search(rf"\b{b}", d))])


def has(p: dict, prefixes: tuple) -> bool:
    """Is this active problem one of these diseases? The code is optional when staff type a problem, so without one the words count."""
    if p.get("status", "active") != "active":
        return False
    if p.get("code"):
        return p["code"].startswith(prefixes)
    words = p.get("description") or ""
    return prefixes == LUNG and any(not _NOT_THEIRS.search(words[:m.start()]) or _HAS_IT.match(words, m.end()) for m in _LUNG_WORDS.finditer(words))


def _matches_allergy(drug: str, substance: str) -> bool:
    d, s = _with_generic(drug), substance.lower().replace("-", " ").strip()
    d, s = (re.sub(r"\bquinolone", "fluoroquinolone", re.sub(r"\bpcn\b", "penicillin", x.replace("sulph", "sulf"))) for x in (d, s))   # as clinics write them
    if s and s in d or any(g in d for b, gs in BRANDS.items() if re.search(rf"\b{b}", s) for g in gs.split()):
        return True
    return any(cls in s or cls == "sulfa" and "sulfonamide" in s for cls, frags in ALLERGY_CLASSES.items()
               if any(f in d for f in frags))


def on_the_list(allergies: list[dict], problems: list[dict], medications: list[dict]) -> list[dict]:
    """The same checks for what the patient already takes: an allergy or asthma recorded after the drug was started. A warning on the
    chart, never a stop: nothing is being prescribed."""
    return [{**a, "id": f"chart:{a['id']}", "severity": "warn", "message": "On the medication list: " + a["message"]}
            for a in alerts(allergies, problems, [{"name": m["name"]} for m in medications])]


def alerts(allergies: list[dict], problems: list[dict], meds: list[dict], recalls: list[dict] | None = None,
           today: dt.date | None = None) -> list[dict]:
    """meds: drafts from this visit ({"name": ...}). Returns [{id, severity, message, source}]."""
    out = []
    seen: dict[str, int] = {}
    for m in meds:
        name = m["name"]
        # Identity of a medication line = its drug name + its occurrence among same-named lines (#1, #2): two lines of
        # the same drug are two lines (a reorder renumbers and asks again, never silently moves a confirmation).
        key = name.lower().strip()[:40]
        seen[key] = n = seen.get(key, 0) + 1
        stopping = re.match(r"\W*(?:stop|discontinue|hold)\b", str(m.get("sig") or ""), re.I)
        for a in allergies:
            if _matches_allergy(name, a["substance"]):
                if a.get("said") and stopping:
                    continue                      # "a rash from brimonidine, stop it": nothing to warn about
                # Identity of an alert = type + medication line + the SOURCE RECORD (allergy_id), so two allergy
                # records that hit the same drug are two alerts. `bound` is everything the physician reviewed: the
                # whole medication line, the allergy record's content and the rule version.
                out.append({"id": f"cds:allergy:{key}#{n}:{_rid(a, 'allergy_id', a['substance'])}", "severity": "stop",
                            "bound": {"med": m, "record": {k: a.get(k) for k in ("substance", "reaction", "severity")},
                                      "rules": RULES_VERSION},
                            "message": f"{name}: allergy to {a['substance']} said today, not on the chart (\u201c{a['said']}\u201d)" if a.get("said") else
                                       f"{name}: documented allergy to {a['substance']}" + (f" ({a['reaction']})" if a.get("reaction") else ""),
                            "source": f"today's dictation; {RULES_VERSION}" if a.get("said") else f"allergy list, recorded {str(a['recorded_at'])[:10]}; {RULES_VERSION}"})
        for frag, (prefixes, why) in DRUG_DISEASE.items():
            if frag in _with_generic(name):
                for p in problems:
                    if p.get("said") and stopping:
                        continue
                    if has(p, prefixes):
                        out.append({"id": f"cds:disease:{key}#{n}:{_rid(p, 'problem_id', p.get('code'))}", "severity": "stop",
                                    "bound": {"med": m, "record": {k: p.get(k) for k in ("code", "description", "eye", "status")},
                                              "rules": RULES_VERSION, "why": why},
                                    "message": f"{name} with {p['description']}: {why}" + (f" (said today: \u201c{p['said']}\u201d; not on the problem list)" if p.get("said") else ""),
                                    "source": f"today's dictation; {RULES_VERSION}" if p.get("said") else f"problem list; {RULES_VERSION}"})
    today = today or dt.date.today()
    for r in recalls or []:
        if r["status"] == "due" and r["due_on"] < today:
            out.append({"id": f"cds:recall:{r['recall_id']}", "severity": "info",
                        "message": f"follow-up was due {r['due_on']} ({r.get('reason') or 'follow-up'})",
                        "source": f"recalls; {RULES_VERSION}"})
    return out
