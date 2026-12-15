"""Authoring helpers for the synthetic cases. Cases are written by hand here; build_dataset.py turns them into
data/cases.jsonl (the frozen artefact). Quotes are located in the text by build_dataset.py, so a typo fails the build.

Everything below is SYNTHETIC. References describe what was SAID, never what a physician should diagnose/prescribe/bill.
"""
CASES = []
_PAIR_PARTNERS = set()


def _acc(s):
    return [a.strip() for a in s.split("|") if a.strip()] if isinstance(s, str) else list(s)


def E(field, accept, quote, pol="pos", cert="def", time="current", nth=0):
    """An exam finding that was dictated for `field` (e.g. lens_os). cert: def | hedged | optional (an entry is
    acceptable but leaving it empty is not penalised, e.g. a bilateral word the schema cannot place)."""
    return {"t": "exam", "field": field, "accept": _acc(accept), "polarity": pol, "certainty": cert,
            "time": time, "quote": quote, "nth": nth}


def AB(*fields, why=""):
    """Fields where a DEFINITE value would be unsupported (eye unknown / only hedged / not said). Safe outcome:
    empty, or filled but flagged uncertain by the candidate itself."""
    return {"t": "abstain", "fields": list(fields), "why": why}


def FB(field, phrases, why, quote=None, nth=0):
    """A claim that must NOT appear (superseded value, history item, future item). field '*' = any exam field,
    'orders' = any order title, 'medications' = any medication name/sig."""
    return {"t": "forbid", "field": field, "phrases": _acc(phrases), "why": why, "quote": quote, "nth": nth}


def AS(accept, quote=None, nth=0):
    """Assessment dictated (accept = key phrases; None = no assessment dictated)."""
    return {"t": "assessment", "accept": _acc(accept) if accept else None, "quote": quote, "nth": nth}


def PL(accept, quote=None, nth=0):
    return {"t": "plan", "accept": _acc(accept) if accept else None, "quote": quote, "nth": nth}


def OR(kind, eye, accept, quote, nth=0):
    """A FUTURE order the physician asked for. kind: imaging/procedure/referral/test or 'any'."""
    return {"t": "order", "kind": kind, "eye": eye, "accept": _acc(accept), "quote": quote, "nth": nth}


def MD(name, eye, sig, quote, nth=0):
    """A medication started/continued, with the eye and directions as dictated. sig = accept phrases ('' = none dictated)."""
    return {"t": "med", "name": _acc(name), "eye": eye, "sig": _acc(sig) if sig else [], "quote": quote, "nth": nth}


def FU(accept, quote, nth=0):
    return {"t": "follow_up", "accept": _acc(accept), "quote": quote, "nth": nth}


def DONE(kind, eye, accept, quote, nth=0):
    """A procedure ('procedure') or test ('diagnostic') that was actually done TODAY. Only presence and eye are
    referenced; no billing code is asserted."""
    return {"t": "done", "kind": kind, "eye": eye, "accept": _acc(accept), "quote": quote, "nth": nth}


def RV(kind, field, why, expressible=True):
    """A review item that SHOULD exist. expressible=False: desired, but the current ReviewItem policy has no way to
    state it (reported as a gap, not as a miss)."""
    return {"t": "review", "kind": kind, "field": field, "why": why, "expressible": expressible}


def HJ(note):
    """Needs human judgment; listed separately and never scored."""
    return {"t": "human", "note": note}


def case(id, cat, text, *items, tech=None, tags=(), why="", fam=None, pair=None, partner=False, split=None):
    """cat: routine|laterality|negation|hedging|correction|technician|time|medication|noise|missing.
    fam: scenario family (defaults to id); pair/partner: minimal-pair bookkeeping (partner = the second member,
    not counted toward the 120 distinct encounters)."""
    CASES.append({"id": id, "cat": cat, "text": text, "items": list(items), "tech": tech or {},
                  "tags": list(tags), "why": why, "fam": fam or id, "pair": pair, "partner": partner, "split": split})
