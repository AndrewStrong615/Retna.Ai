"""Clinical decision support: a few patient-specific checks, deterministic and versioned.

Shown to the physician on the visit screen; an alert with severity "stop" must be acknowledged before
signing. Kept short on purpose (alert fatigue). DEMO RULE SET: written for this scaffold from common
ophthalmic teaching points, not a maintained clinical knowledge base; a clinic deployment must replace it
with a licensed, updated source (e.g. a drug-interaction database) and record that source's version here.
"""
import datetime as dt

RULES_VERSION = "aetheris-demo-cds 2026-12-10"

# Allergy class -> drug name fragments that belong to it (lower case).
ALLERGY_CLASSES = {
    "sulfa": ["sulfa", "acetazolamide", "methazolamide", "dorzolamide", "brinzolamide", "sulfacetamide"],
    "penicillin": ["penicillin", "amoxicillin", "ampicillin", "dicloxacillin"],
    "fluoroquinolone": ["moxifloxacin", "ofloxacin", "ciprofloxacin", "gatifloxacin", "besifloxacin"],
    "beta blocker": ["timolol", "betaxolol", "levobunolol", "carteolol"],
}
# Drug fragment -> (ICD-10 prefixes of problems it is risky with, reason).
DRUG_DISEASE = {
    "timolol": (("J45", "J44"), "non-selective beta blocker drops can cause bronchospasm in asthma/COPD"),
    "levobunolol": (("J45", "J44"), "non-selective beta blocker drops can cause bronchospasm in asthma/COPD"),
    "carteolol": (("J45", "J44"), "non-selective beta blocker drops can cause bronchospasm in asthma/COPD"),
}


def _rid(rec: dict, col: str, fallback) -> str:
    """Short stable id of the chart record behind an alert (its primary key; no patient data)."""
    return str(rec.get(col) or fallback or "-").replace("-", "")[:12]


def _matches_allergy(drug: str, substance: str) -> bool:
    d, s = drug.lower(), substance.lower().strip()
    if s and s in d:
        return True
    return any(s.startswith(cls) or cls in s for cls, frags in ALLERGY_CLASSES.items()
               if any(f in d for f in frags))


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
        for a in allergies:
            if _matches_allergy(name, a["substance"]):
                # Identity of an alert = type + medication line + the SOURCE RECORD (allergy_id), so two allergy
                # records that hit the same drug are two alerts. `bound` is everything the physician reviewed: the
                # whole medication line, the allergy record's content and the rule version.
                out.append({"id": f"cds:allergy:{key}#{n}:{_rid(a, 'allergy_id', a['substance'])}", "severity": "stop",
                            "bound": {"med": m, "record": {k: a.get(k) for k in ("substance", "reaction", "severity")},
                                      "rules": RULES_VERSION},
                            "message": f"{name}: documented allergy to {a['substance']}"
                                       + (f" ({a['reaction']})" if a.get("reaction") else ""),
                            "source": f"allergy list, recorded {str(a['recorded_at'])[:10]}; {RULES_VERSION}"})
        for frag, (prefixes, why) in DRUG_DISEASE.items():
            if frag in name.lower():
                for p in problems:
                    if p.get("status", "active") == "active" and str(p.get("code") or "").startswith(prefixes):
                        out.append({"id": f"cds:disease:{key}#{n}:{_rid(p, 'problem_id', p.get('code'))}", "severity": "stop",
                                    "bound": {"med": m, "record": {k: p.get(k) for k in ("code", "description", "eye", "status")},
                                              "rules": RULES_VERSION, "why": why},
                                    "message": f"{name} with {p['description']}: {why}",
                                    "source": f"problem list; {RULES_VERSION}"})
    today = today or dt.date.today()
    for r in recalls or []:
        if r["status"] == "due" and r["due_on"] < today:
            out.append({"id": f"cds:recall:{r['recall_id']}", "severity": "info",
                        "message": f"follow-up was due {r['due_on']} ({r.get('reason') or 'follow-up'})",
                        "source": f"recalls; {RULES_VERSION}"})
    return out
