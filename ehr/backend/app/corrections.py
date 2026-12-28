"""A correction said about the finished note: one whole known sentence becomes one row with before and after, and one press makes exactly that change.

Before, "Cancel the OCT." or "The timolol is for the left eye only." said after the note was made changed nothing: the physician had to find the line and change it by
hand, and the plan sentence with the old value as well.

Rules
- look() stores nothing and changes nothing. It answers what a press WOULD change, worked out from the note as it stands on the screen; the page makes the change.
- The grammar is closed. A sentence is one of the forms below with every word known, and what it names stands in the note; else there is no row and everything is as it was
  before ("Cancel the OCT, we did it last month."). To understand more add words or a form, never let an unknown word pass.
- Two lines that fit are two rows, and nobody chooses for the physician. "It" and "that" name nothing.
- The same press changes the plan sentence that says the old value, or takes it out, but only if that sentence is a plain instruction we can read whole (told.rows). Any
  other sentence that speaks of the thing is shown: "The plan still says: ...".
- It changes today's note, never the chart. "Stop timolol" is an instruction for the plan and never "take out"; a drug that is on the patient's list stays there, and the row says so.
- `settles` names the questions this change itself raises ("the dictation never says 3 months"): the press answers those and no others. "field", "field[|words the question must hold", or for an order that is taken out "field~its words~the words of
  the orders that stay".
"""
import re
from uuid import UUID

from fastapi import Depends
from pydantic import BaseModel, Field

from . import agreement, auth, cds, coverage, diagnosis_search, directions, order_eye, own_words, paper_words, returns, scribe, told
from . import said_findings as sf
from . import scribe_review as sr
from .main import _own_open_encounter, app, chart_lists, conn_for
from .physician_drafts import DraftContent

I = re.I
LONG, MOST = 600, 6            # characters and sentences looked at in one go

_EYE_WORD = {"OD": "right eye", "OS": "left eye", "OU": "both eyes"}
_E = r"(?:(?:the )?(?:right|left)(?: eye)?(?: only)?|both(?: eyes)?|os|ou)"      # not "od": beside a drug it is "once a day"
_LEAD = re.compile(r"\W*(?:(?:(?:hey )?(?:chart|charge)(?=\W*[, .:])|please|actually|sorry|oh|wait|okay|ok|um|uh|correction|no(?=,)|can you|could you|let'?s|i mean)\b[\s,]*)+", I)
_TAIL = re.compile(r"[\s,]*\b(?:please|sorry|actually|thanks|thank you)\W*$", I)
_NOW = r"(?: instead)?"

_REMOVE = r"(?:take out|remove|delete|leave out|scratch|strike|cancel|never ?mind|forget)"
_CUTS = [re.compile(x, I) for x in (rf"{_REMOVE} (?P<what>.+)", r"take (?P<what>.+) out", r"leave (?P<what>.+) out")]
_CUTS_ORDER = [*_CUTS, *(re.compile(x, I) for x in (r"skip (?P<what>.+)", r"(?:do not|don'?t|we (?:do not|don'?t)) (?:order|get|do|need) (?P<what>.+)", r"no need for (?P<what>.+)",
                                                  r"no (?P<what>.+?) just (?P<keep>.+)", r"just (?P<keep>.+?) no (?P<what>.+)", r"no (?P<what>.+)"))]
_CUTS_DRUG = [*_CUTS, *(re.compile(x, I) for x in (r"(?:do not|don'?t) (?:start|prescribe) (?P<what>.+)",))]
_FROM = re.compile(r" from (?:the |my |today'?s )?(?:note|plan|orders?|prescriptions?|assessment)$", I)
_SMALL = frozenset("the a an her his their order orders for of to and test tests scan imaging request referral refer consult prescription rx drop drops eyedrops eye eyes new".split())

# not from the middle of a number: "1.5 months", "3 1/2 months" are no "5 months"
_IV = re.compile(rf"(?<![\d.,/-])(?<!\d )\b(?:about )?{told._N}(?: ?(?:to|or|-) ?{told._N})?[ -](?:days?|weeks?|months?|years?|wks?|mos?)\b", I)
_WHEN = rf"(?:in |to )?(?P<new>{_IV.pattern})"
_NOT_WHEN = rf"(?: (?:not|instead of|rather than) (?:in )?(?P<old>{_IV.pattern}|\d+|{told._N}))"
_VISIT = r"(?:the |her |his |their )?(?:follow[ -]?up(?: visit| appointment)?|return(?: visit)?|next visit|recheck)"
_FOLLOW = [re.compile(x, I) for x in (
    rf"(?:change|make|move|set|switch) {_VISIT} (?:to |at |in )?{_WHEN}{_NOT_WHEN}?{_NOW}",
    rf"(?:{_VISIT}|come back|rtc|see (?:her|him|them)(?: back)?|have (?:her|him|them) (?:return|come back))(?: (?:is|should be))? {_WHEN}(?:{_NOT_WHEN}| instead)")]

_CUP = r"(?:optic nerve|nerve|optic disc|disc|cup(?: to |-to-|/)disc(?: ratio)?|c/?d(?: ratio)?|cup)"
_NUM = r"(?:0?\.\d{1,2})"
_SIDED = r"(?P<{0}>right|left)"
_CUPS = [re.compile(x, I) for x in (
    rf"(?:change |make |set )?(?:the )?(?:(?P<a>right|left) )?{_CUP}(?: (?:(?:on|in|of|for) )?(?:the )?(?P<b>right|left)(?: eye)?)? (?:is |to |should be |= ?)?(?P<new>{_NUM})(?: (?:not|instead of|rather than) (?P<old>{_NUM}))?{_NOW}",)]
_FINDING = [re.compile(x, I) for x in (
    r"(?:change|make|set) (?:the )?(?P<where>.+?) to (?P<new>.+?)(?: (?:not|instead of) (?P<old>.+))?",
    r"(?:the )?(?P<where>.+?) (?:is|has|shows|should be|should say|should have) (?P<new>.+?)(?: (?:not|instead of) (?P<old>.+))?")]

_FREQ = rf"(?:{told._OFTEN.pattern})"
_DRUG_EYE = [re.compile(x, I) for x in (
    rf"(?P<what>.+?)(?: (?:is|should be|goes))?(?: only)? (?:for|in|to) (?P<eye>{_E})(?: only)?(?: (?:not|instead of) (?:for |in )?(?P<old>{_E}))?{_NOW}",
    rf"(?P<what>.+?)(?: (?:is|should be))? (?P<eye>{_E})(?: only| instead| (?:not|instead of) (?:for |in )?(?P<old>{_E}))",
    rf"(?:make|change|switch|put) (?P<what>.+?) (?:only )?(?:to |for |in )?(?P<eye>{_E})(?: only)?(?: (?:not|instead of) (?:for |in )?(?P<old>{_E}))?{_NOW}")]
_DRUG_SIG = [re.compile(x, I) for x in (
    rf"(?:make|change) (?P<what>.+?) (?:to )?(?P<new>{_FREQ})(?: (?:not|instead of) (?P<old>{_FREQ}|once|twice|\w+ times))?{_NOW}",
    rf"(?P<what>.+?)(?: (?:is|should be))? (?P<new>{_FREQ})(?: (?:not|instead of) (?P<old>{_FREQ}|once|twice|\w+ times)| instead)")]

_STAGES = ("mild", "moderate", "severe", "early", "intermediate", "advanced")
_ST = rf"(?:{'|'.join(_STAGES)})"
_OF_IT = r"(?:it|(?:the )?(?:stage|severity|assessment|diagnosis|glaucoma|retinopathy|macular degeneration|cataract|dry eyes?))"
_STAGE = [re.compile(x, I) for x in (
    rf"(?:(?:make|change) {_OF_IT} (?:to )?|{_OF_IT} (?:is|should be) |it'?s )?(?P<new>{_ST})(?: stage)? (?:not|instead of) (?P<old>{_ST})(?: stage)?",
    rf"change (?:the )?(?P<old>{_ST})(?: stage)? to (?P<new>{_ST})(?: stage)?",
    rf"(?:make|change) {_OF_IT} (?:from (?P<old>{_ST}) )?(?:to )?(?P<new>{_ST})(?: stage)?")]
_CODE = re.compile(r"(?:the )?(?:(?:diagnosis|code|diagnosis code)(?: of)? )?(?P<code>[a-tv-z]\d[0-9a-z](?:\.?[0-9a-z]{1,4})?)", I)
_DX = re.compile(r"(?:the )?(?:(?:diagnosis|code|diagnosis code) (?:of |for )?(?P<a>.+)|(?P<b>.+?) (?:diagnosis|code))", I)


class Look(BaseModel):
    words: str = Field(max_length=20000)
    note: DraftContent


# ---------- small helpers ----------
def _cut(t: str) -> str:
    t = re.sub(r"\s+([,.;])", r"\1", " ".join(t.split())).strip(" ,;")
    return t


def _side(text: str | None) -> str | None:
    t = (text or "").lower()
    return "OU" if "both" in t or t == "ou" else "OD" if "right" in t else "OS" if "left" in t or t == "os" else None


def _content(note, **changed) -> dict:
    """The part of the note a press replaces, whole, as the page holds it."""
    return {k: ([x.model_dump(mode="json") for x in v] if isinstance(v, list) else v) for k, v in changed.items()}


def _of_eye(eye: str) -> str:
    return f", {_EYE_WORD[eye]}" if eye in _EYE_WORD else ""


def _row(what: str, was: str, now: str | None, change: dict, *, plan=None, notes=(), settles=()) -> dict:
    """what: "Follow-up"; was, now: the two values (now None: it is taken out); plan: (sentence, what stands there instead or None); change: findings / orders / ... as they will stand."""
    return {"what": what, "was": was, "now": now, "plan": {"was": plan[0], "now": plan[1]} if plan else None, "notes": list(notes), "settles": list(settles), "set": change}


# ---------- the plan ----------
class _Plan:
    """The plan's sentences, each with its instructions where all of it can be read."""

    def __init__(self, text: str | None):
        self.text = text or ""
        self.sentences = []
        for a, z in sr.sentences(self.text):
            s = self.text[a:z]
            head = re.match(r"\s*(?:plan\s*:\s*)?", s, I).end()
            body = " ".join(s[head:].split()).rstrip(" .;")
            parts = [(p, told.rows(p)) for p in told._parts(body)]
            # every part an instruction of its own that stands there word for word, else the sentence is only shown
            whole = bool(parts) and all(r and len(r) == 1 and p in body for p, r in parts)
            self.sentences.append((a, z, head, body, [(p, r[0]) for p, r in parts] if whole else None))

    def change(self, speaks, is_it, to=None):
        """(plan as it will stand, (old sentence, new or None) or None, sentences that still speak of it).
        speaks: does this sentence mention the thing at all? is_it: is this instruction the very one? to: its new words (None: taken out)."""
        hits, still = [], []
        for a, z, head, body, parts in self.sentences:
            if not speaks(body):
                continue
            mine = [i for i, (p, r) in enumerate(parts or []) if is_it(p, r)]
            if len(mine) != 1:
                still.append(body)
                continue
            i, others = mine[0], [p for j, (p, _) in enumerate(parts) if j != mine[0]]
            if to is None:
                new = _cut(", ".join(others)) if others else None
                if new and body[:1].isupper():
                    new = new[:1].upper() + new[1:]
            else:
                p = to(parts[i][0])
                if p is None or body.count(parts[i][0]) != 1:
                    still.append(body)
                    continue
                new = body.replace(parts[i][0], p)
            hits.append((a, z, head, body, new))
        if len(hits) != 1:                                   # said twice: nobody knows which one is meant to stay
            return self.text or None, None, [h[3] for h in hits] + still
        a, z, head, body, new = hits[0]
        s = self.text[a:z]
        end = s[len(s.rstrip(" .;")):]
        said = (s[:head] + new + end) if new else s[:head]
        text = _cut_keep(self.text[:a] + said + self.text[z:]) if new else _cut_keep(self.text[:a] + s[:head] + self.text[z:].lstrip())
        return text or None, (body, new), still


def _cut_keep(t: str) -> str:
    return re.sub(r"[ \t]+([.,;])", r"\1", re.sub(r"[ \t]{2,}", " ", t)).strip()


def _still(sentences: list[str], where: str = "plan") -> list[str]:
    return [f"The {where} still says: “{s}”" for s in sentences]


def _told_elsewhere(note, speaks, plan: bool = False) -> list[str]:
    """Sentences outside the plan (a press never changes them) that speak of the thing as well; with plan=True the plan's too."""
    twice = " ".join((note.follow_up or "").split()).rstrip(" .;") in " ".join((note.findings.plan_text or "").split())      # the plan holds it word for word: told once
    boxes = [("assessment", note.findings.assessment_text), *([] if twice else [("follow-up", note.follow_up)]), *([("plan", note.findings.plan_text)] if plan else [])]
    return [x for where, text in boxes for x in _still([" ".join(text[a:z].split()).rstrip(" .;") for a, z in sr.sentences(text or "") if speaks(text[a:z])], where)]


# ---------- orders ----------
def _kinds(text: str) -> set:
    """What an order is about: named tests and services, else its own words."""
    return told._things(re.sub(r"\b(?:visual )?fields?\b", "visual field", text, flags=I))


_WORDS_OF = {"a visual field": "visual field fields hvf humphrey", "OCT": "oct octs", "fundus photos": "photo photos fundus picture pictures", "macula": "macula macular retina retinal",
             "optic nerve": "optic nerve nerves disc rnfl"}


# A bare structure or disease is no order: "No glaucoma." is a finding, "Take out the cataract." an operation. The words must name a test, a treatment, or say that they mean a referral.
_ASKS_FOR = re.compile(rf"\b(?:refer\w*|consult\w*|specialist|surgeon|clinic|service|surgery|repair|extraction|labs?|blood ?work|orders?|esr|crp|cbc|a1c|biops\w+|cultures?)\b", I)
_JOINED = re.compile(r"[,;/&+]|\b(?:and|with|plus|then|or)\b", I)


def _names_order(what: str, title: str) -> bool:
    """Do these words name this order, and nothing beyond it?"""
    k = _kinds(what)
    if not k or not k <= _kinds(title) or not (_ASKS_FOR.search(what) or told._THING.search(what)):
        return False
    # "ESR, CRP and CBC", "MRI brain and orbits with contrast": more than one thing in one line, so every word of it must be named
    if _JOINED.search(title.strip(" ,;")) and not set(sr.words(title)) - _SMALL - _JOINERS <= set(sr.words(what)):
        return False
    # the same without a comma: "Labs ESR CRP", "OCT macula RNFL", "MRI brain orbits". Whoever names one part of it may want to keep the rest
    has, named = _parts_of(title), _parts_of(what)
    if named and len(has) > 1 and has != named:
        return False
    # "the fundus photos" are not the photos of another place
    if re.search(r"\bfundus\b", what, I) and not re.search(r"\bfundus\b", title, I) and not set(sr.words(title)) <= _SMALL | _PHOTO:
        return False
    known = _SMALL | set(sr.words(title)) | {w for x in k for w in _WORDS_OF.get(x, x).lower().split()}
    return all(w in known or w.rstrip("s") in known for w in sr.words(what))


_PHOTO = frozenset("photo photos photograph photographs photography picture pictures color colour retina retinal disc discs macula macular please get obtain repeat take right left both od os ou".split())
_PART = {"macula": r"macula\w*", "nerve": r"(?:optic )?(?:nerves?|discs?|disks?)|rnfl|onh", "cells": r"gcc|ganglion", "retina": r"retina\w*", "brain": r"brain|head", "orbits": r"orbit\w*", "neck": r"neck|carotids?", "chest": r"chest",
         "spine": r"spine", "front": r"anterior segment|angles?", "cornea": r"cornea\w*", "24-2": r"24-2", "10-2": r"10-2", "30-2": r"30-2", "esr": r"esr|sed(?:imentation)? rate", "crp": r"crp|c-reactive protein", "cbc": r"cbc|blood count",
         "a1c": r"(?:h(?:b|gb|emoglobin ))?a1c", "ace": r"ace", "lysozyme": r"lysozyme", "syphilis": r"rpr|fta\w*|vdrl|syphilis|treponem\w*", "tb": r"quantiferon|ppd|tb", "ana": r"ana", "rf": r"rf|rheumatoid factor", "hla": r"hla\S*", "lyme": r"lyme",
         "tsh": r"tsh|thyroid\w*", "lipids": r"lipids?|lipid panel", "bmp": r"[bc]mp", "glucose": r"glucose", "anca": r"anca", "platelets": r"platelets?", "ct": r"cta?", "mri": r"mr[iav]", "oct": r"octa?", "field": r"fields?|hvfs?", "photos": r"photo\w*|pictures?"}
_PART_RX = {k: re.compile(rf"(?<![\w-])(?:{v})(?![\w-])", I) for k, v in _PART.items()}
_WHOLE_TEST = {"ct", "mri", "oct", "field", "photos"}


def _parts_of(text: str) -> set[str]:
    """What exactly is looked at: the places and the single blood tests a line names. Two kinds of test in one line count as well; the only one does not."""
    got = {k for k, rx in _PART_RX.items() if rx.search(text)}
    tests = got & _WHOLE_TEST
    return got if len(tests) > 1 else got - tests


_JOINERS = frozenset("and with plus then or".split())


def _eye_of(o) -> str:
    """The eye of an order; the offline note maker leaves "both eyes" in the title."""
    if o.eye != "NA":
        return o.eye
    split = told._eye(o.title)
    return split[1] if split else "?"


def _bare(what: str) -> tuple[str, str] | None:
    """The thing without its eye."""
    got = told._eye(what)
    return got if got and got[0] else None


def _same_order(o):
    want, eye = _kinds(o.title), _eye_of(o)
    return lambda p, r: r["list"] == "orders" and (sr.words(p) == sr.words(o.title) or _kinds(r["title"]) == want and bool(want) and (r["eye"] == eye or eye == "NA"))


def _speaks_of(title: str):
    want = _kinds(title)
    return lambda s: bool(want & _kinds(s)) or sr.words(title) == sr.words(s)


def _asks_for(title: str):
    """Does this sentence speak of the test or treatment itself, and not only of the disease or the place it is for?"""
    speaks = _speaks_of(title)
    return lambda s: bool(_ASKS_FOR.search(s) or any(not all(_diseases(w) for w in m[0].split()) for m in told._THING.finditer(s))) and speaks(s)      # "cataract" alone is the disease


def _orders(what: str, note) -> list:
    if not (split := _bare(what)):
        return []
    bare, eye = split
    return [o for o in note.orders if _names_order(bare, told._EYE.sub(" ", o.title)) and (eye == "NA" or _eye_of(o) == eye)]


def _cut_order(what: str, note, plan: _Plan) -> list[dict]:
    out = []
    for o in _orders(what, note):
        text, sentence, still = plan.change(_speaks_of(o.title), _same_order(o))
        rest = [x for x in note.orders if x is not o]
        if any(_kinds(x.title) & _kinds(o.title) for x in rest):      # "OCT macula" beside "OCT optic nerve": the plan's sentence about the other one is no news
            still = [s for s in still if not any(sr.words(s) == sr.words(x.title) or _kinds(s) == _kinds(x.title) != _kinds(o.title) for x in rest)]
        eye = "" if told._EYE.search(o.title) else _of_eye(o.eye)
        still = _still(still) + [f"Still on the claim as done today: {c.code} {c.description}" for c in [*note.billing.diagnostics, *note.billing.procedures] if _kinds(c.description) & _kinds(o.title)]
        still += _told_elsewhere(note, _asks_for(o.title))
        out.append(_row("Take out the order", f"{o.title}{eye}", None, {**_content(note, orders=rest), **_plan_set(text, sentence)}, plan=sentence, notes=still, settles=_order_fields(o, rest)))
    if out:
        return out
    # nothing was filed, but the plan asks for it in a plain sentence of its own
    for *_, body, parts in plan.sentences:
        for p, r in parts or []:
            if r["list"] == "orders" and (split := _bare(what)) and _names_order(split[0], r["title"]) and split[1] in ("NA", r["eye"]):
                o = scribe.Order(kind=r["kind"], title=r["title"], eye=r["eye"])
                text, sentence, still = plan.change(_speaks_of(o.title), _same_order(o))
                if sentence:
                    out.append(_row("Take out of the plan", p, None, _plan_set(text, sentence), plan=sentence, notes=_still(still), settles=_order_fields(o, note.orders)))
    return out


def _order_fields(o, others) -> list[str]:
    """The question "an order was dictated (...) but is not in the draft" about this very order: "field~its words~the words of the other orders". The page takes it as answered
    only if the quoted words hold this order and, beside it, nothing but the others."""
    words = lambda x: " ".join(w for w in sr.words(told._EYE.sub(" ", x.title)) if w not in _SMALL)      # noqa: E731
    fields = [f for _, f, _ in coverage.unfiled(scribe.offline("."), f"Plan: order {told._EYE.sub(' ', o.title)}.") if f.startswith("orders[")]
    return [f"{f}~{words(o)}~{' '.join(map(words, others))}" for f in dict.fromkeys(fields)]


def _plan_set(text, sentence) -> dict:
    return {"findings": {"plan_text": text}} if sentence else {}


# ---------- prescriptions ----------
def _drug(what: str) -> tuple[str, list[str]] | None:
    """(the one drug these words name, the other words that say which bottle)."""
    found = own_words._drugs(what)
    if len(found) != 1:
        return None
    a, b, n = found[0]
    rest = [w for w in re.findall(r"[^\s,]+", (what[:a] + " " + what[b:]).lower()) if w.strip(".") not in _SMALL]
    return n, rest


def _lines(what: str, meds) -> list:
    got = _drug(what)
    if not got:
        return []
    n, rest = got
    short = [w for w in sr.words(what) if len(w) > 2 and w not in _SMALL]      # "the pred" beside prednisolone and prednisone: either one may be meant
    if any(not directions.same_drug(m.name, n) and any(y.startswith(w) for y in sr.words(m.name)) for m in meds for w in short):
        return []
    return [m for m in meds if directions.same_drug(m.name, n) and all(w in m.name.lower().split() for w in rest)]


def _is_drug(m, eye=True):
    return lambda p, r: r["list"] == "medications" and directions.same_drug(r["name"], m.name) and (not eye or r["eye"] == m.eye)


def _names_drug(n: str):
    return lambda s: any(directions.same_drug(n, x) for *_, x in own_words._drugs(s))


def _on_list(n: str, active) -> list:
    return [m for m in active if directions.same_drug(m["name"], n)]


def _of_med(m) -> str:
    return f"{m.name}{_of_eye(m.eye)}: {m.sig}"


def _kept(n: str, active) -> list[str]:
    return ["It stays on the patient’s medication list."] if _on_list(n, active) else []


def _planned(what: str, note, plan: _Plan) -> list:
    """A drug that stands in the plan alone, in a plain sentence we can read, and nowhere in the prescriptions."""
    got = _drug(what)
    if not got or got[1] or any(directions.same_drug(m.name, got[0]) for m in note.medications):
        return []
    found = [r for *_, parts in plan.sentences for p, r in parts or [] if r["list"] == "medications" and directions.same_drug(r["name"], got[0])]
    return [scribe.MedDraft(name=r["name"], eye=r["eye"], sig=r["sig"]) for r in found] if len(found) == 1 else []


def _cut_drug(what: str, note, plan: _Plan, active) -> list[dict]:
    split = _bare(what)
    if not split or not _drug(split[0]):
        return []
    bare, eye = split
    out = []
    for m in (x for x in _lines(bare, note.medications) if eye in ("NA", x.eye)):
        text, sentence, still = plan.change(_names_drug(m.name), _is_drug(m))
        out.append(_row("Take out the prescription", _of_med(m), None, {**_content(note, medications=[x for x in note.medications if x is not m]), **_plan_set(text, sentence)},
                        plan=sentence, notes=[*_still(still), *_told_elsewhere(note, _names_drug(m.name)), *_kept(m.name, active)], settles=_drug_fields(m.name, [x for x in note.medications if x is not m])))
    if out:
        return out
    for m in _planned(bare, note, plan):
        if eye not in ("NA", m.eye) or _on_list(m.name, active):      # a drug the patient uses already: "take out" could mean that it is stopped
            continue
        text, sentence, still = plan.change(_names_drug(m.name), _is_drug(m))
        if sentence:
            out.append(_row("Take out of the plan", _of_med(m), None, _plan_set(text, sentence), plan=sentence, notes=[*_still(still), *_told_elsewhere(note, _names_drug(m.name)), "Nothing is prescribed."], settles=_drug_fields(m.name)))
    return out


def _drug_fields(name: str, left=()) -> list[str]:
    if any(directions.same_drug(m.name, name) for m in left):      # another line of this drug stays: an open question may be about that one
        return []
    return [f"medications[{n}" for n in dict.fromkeys([sr.item_key(name, {}).split("#")[0], *(x for *_, x in own_words._drugs(name))])]


def _change_drug(what: str, note, plan: _Plan, change, words) -> list[dict]:
    """change: the line as it will stand, or None; words: the plan's instruction in its new words, or None."""
    if not _drug(what):
        return []
    filed = _lines(what, note.medications)
    out = []
    for m in filed or _planned(what, note, plan):
        new = change(m)
        if not new or m.refill or any(x is not m and directions.same_drug(m.name, x.name) and _meet(x.eye, new.eye) for x in note.medications):
            continue                                          # a refill is the list's own line, word for word; and no two lines of one drug for one eye
        text, sentence, still = plan.change(_names_drug(m.name), _is_drug(m), lambda p, m=m, new=new: words(p, m, new))
        if not filed and not sentence:
            continue
        meds = [new if x is m else x for x in note.medications] if filed else [*note.medications, new]
        out.append(_row("Change the prescription" if filed else "Prescribe", _of_med(m), _of_med(new), {**_content(note, medications=meds), **_plan_set(text, sentence)}, plan=sentence,
                        notes=[*_still(still), *_told_elsewhere(note, _names_drug(m.name)), *([] if filed else ["It was only in the plan. This also prescribes it."]), *_other_eye(new.eye, note)],
                        settles=[*_drug_fields(m.name), *(["how often"] if new.sig != m.sig else [])] if sum(directions.same_drug(m.name, x.name) for x in meds) == 1 else []))
    return out


def _meet(a: str, b: str) -> bool:
    """Do these two share an eye? An eye nobody knows may be the same one."""
    both = {"OD": {"OD"}, "OS": {"OS"}}
    return bool(both.get(a, {"OD", "OS"}) & both.get(b, {"OD", "OS"}))


def _other_eye(eye: str, note) -> list[str]:
    about = sr.sides(note.findings.assessment_text or "")
    return [f"The assessment is about the {_EYE_WORD[next(iter(about))]}."] if len(about) == 1 and eye in ("OD", "OS") and eye not in about else []


def _reads_as(p: str, **want) -> str | None:
    """The changed instruction, if it is read as exactly the changed line."""
    r = told.rows(p)
    return p if r and len(r) == 1 and all(r[0].get(k) == v or k == "sig" and sr.words(r[0][k]) == sr.words(v) for k, v in want.items()) else None


def _swap_eye(p: str, eye: str) -> str | None:
    """The one eye of these words replaced."""
    found = list(told._EYE.finditer(p))
    if len(found) != 1:
        return None
    m = found[0]
    g = next(k for k in ("od", "os", "ou") if m[k])
    a, b = m.span(g)
    new = _EYE_WORD[eye] if len(m[g]) > 2 else eye
    return p[:a] + new + p[b:]


# ---------- the forms ----------
_NO_VISIT = re.compile(r"\b(?:discharg\w*|released?|as needed|prn|no (?:further|more|routine|need)|only if|elsewhere|transfer\w*)\b", re.I)      # a plan that wants no visit here: which of the two counts is no plain question


def _follow_up(s: str, note, plan: _Plan) -> list[dict]:
    m = next((m for rx in _FOLLOW if (m := rx.fullmatch(s))), None)
    had = (note.follow_up or "").strip()
    found = list(_IV.finditer(had))
    if m and not had and not m["old"] and not returns.return_days(None, note.findings.plan_text) and not any(scribe.FOLLOW.search(x[3]) or _IV.search(x[3]) or _NO_VISIT.search(x[3]) for x in plan.sentences):      # nothing to replace: it is the plain return visit
        said = f"Return in {m['new']}"
        return [_row("Follow-up", "", said, {"follow_up": said}, settles=["follow_up"])] if len(returns.return_days(said, None)) == 1 else []
    if not m or len(found) != 1:
        return []
    old, new = found[0], m["new"]
    if m["old"] and not _agrees(m["old"], old[0]) or sr.words(old[0]) == sr.words(new):
        return []
    said = had[:old.start()] + new + had[old.end():]
    if len(returns.return_days(said, None)) != 1 or len(returns.return_days(had, None)) != 1:
        return []

    def is_it(p, r):
        return r["list"] == "follow_up" and [sr.words(x[0]) for x in _IV.finditer(p)] == [sr.words(old[0])]
    speaks = lambda b: scribe.FOLLOW.search(b) and _IV.search(b) or any(sr.words(x[0]) == sr.words(old[0]) for x in _IV.finditer(b))      # noqa: E731
    text, sentence, still = plan.change(speaks, is_it, lambda p: _IV.sub(new, p, count=1))
    return [_row("Follow-up", had, said, {"follow_up": said, **_plan_set(text, sentence)}, plan=sentence, notes=_still(still), settles=["follow_up"])]


_DIGIT = {w: str(n) for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}


def _agrees(said: str, stands: str) -> bool:
    """"not 4" / "not four months" against "4 months"."""
    a, b = ([_DIGIT.get(w, w).rstrip("s") for w in sr.words(x) if w != "about"] for x in (said, stands))
    return a == b or len(a) == 1 and a[0] == b[0] and len(b) == 2


def _label(field: str) -> str:
    fam, eye = field.rsplit("_", 1)
    name = "optic nerve" if fam == "optic_nerve" else fam.replace("_", " ")
    return f"{name[:1].upper()}{name[1:]}, {_EYE_WORD[eye.upper()]}"


def _cup(s: str, note) -> list[dict]:
    m = next((m for rx in _CUPS if (m := rx.fullmatch(s))), None)
    if not m or m["a"] and m["b"] and m["a"].lower() != m["b"].lower() or not (m["a"] or m["b"] or m["old"]):
        return []
    out = []
    for f in ([f"optic_nerve_{_side(m['a'] or m['b']).lower()}"] if m["a"] or m["b"] else ["optic_nerve_od", "optic_nerve_os"]):
        had = getattr(note.findings, f) or ""
        found = list(re.finditer(r"(?<![\d.])0?\.\d{1,2}(?!\d)", had))
        if len(found) != 1 or m["old"] and float(m["old"]) != float(found[0][0]) or float(m["new"]) == float(found[0][0]):
            continue
        new = m["new"] if m["new"].startswith("0") else "0" + m["new"]
        said = had[:found[0].start()] + new + had[found[0].end():]
        rx = re.compile(rf"(?<![\d.])0?{re.escape(found[0][0].lstrip('0'))}(?!\d)")
        out.append(_row(_label(f), had, said, {"findings": {f: said}}, notes=_told_elsewhere(note, rx.search, plan=True), settles=[f]))
    return out


def _exam(s: str, sorry: bool, note) -> list[dict]:
    for rx in _FINDING:
        m = rx.fullmatch(s)
        if not m or not (sorry or m["old"] or re.match(r"change|make|set|.*\bshould\b", s, I)):
            continue
        found = [f for f in sf.read(f"{m['where']} {m['new']}.", True) if f.families or f.value or f.aside]
        if len(found) != 1 or not found[0].sure or len(found[0].families) != 1 or not found[0].eyes or sf.read(f"{m['where']}.", True) and any(x.value for x in sf.read(f"{m['where']}.", True)):
            continue
        fam, value = found[0].families[0], found[0].value
        if sr.words(value) != sr.words(m["new"]) or not all(w in _SMALL or w in ("right", "left", "both", "od", "os", "ou", "in", "on", *_words_of(fam)) for w in sr.words(m["where"])):
            continue                                          # a word that landed nowhere
        out = []
        for eye in sorted(found[0].eyes):
            f = f"{fam}_{eye.lower()}"
            had = getattr(note.findings, f, None)
            if not had or sr.words(had) == sr.words(value):
                continue
            if m["old"]:
                parts = [p for p in re.split(r"[,;]\s*", had)]
                hit = [i for i, p in enumerate(parts) if sr.words(p) == sr.words(m["old"])]
                if len(hit) != 1:
                    continue
                rest = [p for i, p in enumerate(parts) if i != hit[0]]
                if rest and agreement.is_normal(value, fam):
                    continue                                  # "flat, not drusen" beside an ERM: it cannot be flat and have one
                said = ", ".join(rest if any(sr.words(p) == sr.words(value) for p in rest) else [value if i == hit[0] else p for i, p in enumerate(parts)])
            elif agreement.is_normal(had, fam) and not re.search(r"\d", had):      # a cup of 0.3 would be lost with it
                said = value
            else:
                continue                                      # "ERM, drusen": nobody said which of it is wrong
            was = " ".join(sr.words(m["old"] or had))      # the old words, beside this structure
            told_too = lambda s, was=was: f" {was} " in f" {' '.join(sr.words(s))} " and (len(was.split()) > 1 or not agreement.is_normal(was, fam) or bool(_words_of(fam) & set(sr.words(s))))      # noqa: E731
            out.append(_row(_label(f), had, said, {"findings": {f: said}}, notes=_told_elsewhere(note, told_too, plan=True), settles=[f]))
        return out
    return []


def _words_of(fam: str) -> set[str]:
    from .additions import _label as of      # it has routes, so it needs main, which needs this
    return of(fam) | {"cd"} if fam == "optic_nerve" else of(fam)


def _stage(s: str, note) -> list[dict]:
    m = next((m for rx in _STAGE if (m := rx.fullmatch(s))), None)
    if not m:
        return []
    text = note.findings.assessment_text or ""
    old = (m["old"] or "").lower()
    new = m["new"].lower()
    there = list(re.finditer(rf"\b(?:{old or '|'.join(_STAGES)})\b", text, I))
    if old == new or not there or not old and len(there) != 1 or not old and there[0][0].lower() == new:
        return []
    named, all_of_it = _diseases(s), _diseases(text)
    if not old and not named and len(all_of_it) > 1:         # "Make it moderate." with two diseases in the assessment
        return []
    out = []
    for x in there:
        # "proliferative", "to severe", "not mild": the word belongs to something else
        near = text[max(0, x.start() - 14):x.end() + 14]
        if re.search(rf"\b(?:to|not|no|or|from|versus|vs|than)[ -]{x[0]}\b|\b{x[0]}[ -](?:to|or)\b", near, I):
            return []
        said = text[:x.start()] + (new.capitalize() if x[0][0].isupper() else new) + text[x.end():]
        a, z = next(((a, z) for a, z in sr.sentences(text) if a <= x.start() < z), (0, len(text)))
        was = text[a:z].strip(" .")
        about = _diseases(text[a:z])                          # one disease in this sentence, and the one that was named: else the stage may be another one's
        if len(about) != 1 or named and named != about:
            continue
        if not _stage_of(text[a:z], x.start() - a):             # "mild discomfort with drops", "mild macular pucker": not the stage of the disease
            continue
        moved = _staged(note.billing.icd10_codes, x[0].lower(), new, about, _stage_eye(text[a:z], x.start() - a))
        if moved is None:
            return []
        codes, notes = moved
        change = {"findings": {"assessment_text": said}, **({"icd10_codes": [d.model_dump(mode="json") for d in codes]} if codes else {})}
        out.append(_row("Assessment", was, said[a:z + len(new) - len(x[0])].strip(" ."), change, notes=[*notes, *_still([b for *_, b, _ in _Plan(note.findings.plan_text).sentences if re.search(rf"\b{x[0]}\b", b, I)])],
                        settles=["assessment_text"]))
    return out


# Every word that may stand beside a stage. One unknown word: the stage may be that of something else, and there is no row. To understand more add words that describe one of _DISEASES.
_STAGE_WORDS = frozenset("""primary open angle closure narrow secondary pigmentary normal low tension type diabetes mellitus 1 2 ii i with without no proliferative nonproliferative non background diabetic macular degeneration edema age related nonexudative exudative
    neovascular dry wet atrophic nuclear sclerotic sclerosis cortical senile syndrome disease evaporative aqueous deficient chronic stable controlled uncontrolled stage stages severity grade the a an of in on is has and right left both od os ou eye eyes bilateral
    more less now today assessment impression""".split()) | set(_STAGES)
_CLAUSE = re.compile(r"[,;:()]|\b(?:and|but|while|with(?= (?:right|left|od|os)\b))\b", I)


def _clauses(s: str, at: int) -> list[tuple[int, int]]:
    """The parts of a sentence up to and with the one that holds the stage. "and" parts it only between two stages ("mild right eye and severe left eye", not "right and left eye")."""
    cuts = [m for m in _CLAUSE.finditer(s) if not m[0][0].isalpha() or all(re.search(rf"\b{_ST}\b", x, I) for x in (s[:m.start()], s[m.end():]))]
    parts = list(zip([0, *(m.end() for m in cuts)], [*(m.start() for m in cuts), len(s)]))
    return [(a, z) for a, z in parts if a <= at]


def _stage_of(s: str, at: int) -> bool:
    """Is the stage word at this place surely the stage of the disease of this sentence?"""
    if re.match(r"\w+ (?:(?:diabetic|cystoid|macular|corneal|optic|disc) )*(?:o?edema|c?sme|[cd]me)\b", s[at:], I):      # "mild macular edema": the edema's, not the retinopathy's
        return False
    parts = _clauses(s, at)

    def known(a, z):
        return all(w in _STAGE_WORDS or _diseases(w) for w in sr.words(s[a:z]))
    if not known(*parts[-1]):
        return False
    for a, z in reversed(parts):                              # ", left eye mild": the disease was said before, and nothing unknown lies between
        if not known(a, z):
            return False
        if _diseases(s[a:z]):
            return True
    return False


def _stage_eye(s: str, at: int) -> set[str]:
    """The eyes this stage is said of; empty: nobody says."""
    parts = _clauses(s, at)
    a, z = parts[-1]
    if own := sr.sides(s[a:z]):
        return set(own)
    after = s[z:]                                             # "mild, right eye"
    m = re.match(r"[\s,;:]*(?:in |of |the )*(?:(both eyes|ou|bilateral)|(right eye|od)|(left eye|os))\b", after, I)
    if m:
        return {"OD", "OS"} if m[1] else {"OD"} if m[2] else {"OS"}
    for a, z in reversed(parts[:-1]):
        if own := sr.sides(s[a:z]):
            return set(own)
    return set()


# The diseases of an assessment, each by the ways it is said. A word of two groups cannot be: one disease has one name here.
_DISEASES = {"glaucoma": r"glaucoma\w*|poag|ntg|nvg|pxg|pacg|cacg|coag|oag|pseudoexfoliati\w+|ocular hypertension|oht", "retinopathy": r"retinopath\w+|n?pdr|bdr|diabet\w+|dr|macular edema|c?sme|dme",
             "macular degeneration": r"macular degeneration|[aw]?armd|n?v?amd|drusen", "cataract": r"cataracts?|nuclear scleros\w+|nsc?|psc|pco", "dry eye": r"dry eyes?|mgd|meibomian\w*|sicca|keratoconjunctivitis",
             "uveitis": r"uveitis|iritis", "cornea": r"kerat(?!oconjunctivitis)\w+|fuchs\w*|ulcers?|pterygi\w+|dystroph\w+", "lids": r"blephar\w+|ptosis|chalazi\w+|ectropion|entropion", "retina": r"erm|epiretinal|detachment|tears?|pvd|[bc]rvo|[bc]rao|occlusion|myop\w+|holes?",
             "other": r"conjunctivitis|allerg\w+|neuritis|papilledema|\w*tropia|\w*phoria|strabismus|amblyopia|neuropathy|(?<!macular )edema|hemorrhages?"}
_DISEASE_RX = {k: re.compile(rf"\b(?:{v})\b", I) for k, v in _DISEASES.items()}


def _diseases(text: str) -> set[str]:
    return {k for k, rx in _DISEASE_RX.items() if rx.search(text)}


def _code_eyes(name: str) -> set[str]:
    """The eyes a code of the list is for."""
    return {"OD"} if re.search(r"\bright eye\b", name, I) else {"OS"} if re.search(r"\bleft eye\b", name, I) else {"OD", "OS"}


def _staged(codes, old: str, new: str, about: set[str], eyes: set[str]):
    """The diagnosis codes of this disease with the new stage: (codes or None, what to say). None: it is not sure which code is meant."""
    names = diagnosis_search._list()[0]
    has = [d for d in codes if re.search(rf"\b{old}\b", names.get(d.code, d.description), I) and _diseases(re.sub(r"\bwithout\b.*", "", names.get(d.code, d.description))) & about]
    if not has:
        return [], []
    if len({re.sub(r"\b(?:right|left) eye\b|\bbilateral\b", "", names.get(d.code, d.description), flags=I) for d in has}) != 1:
        return None
    by_name = {v: k for k, v in names.items()}
    out, notes = [], []
    for d in codes:
        if d not in has:
            out.append(d)
            continue
        if eyes and not _code_eyes(names.get(d.code, d.description)) <= eyes:      # the words of one eye changed; this code is the other eye's, or speaks for both
            out.append(d)
            if _code_eyes(names.get(d.code, d.description)) & eyes:
                notes.append(f"Diagnosis code {d.code} speaks for both eyes and still says {old}: {names.get(d.code, d.description)}")
            continue
        name = re.sub(rf"\b{old}\b", new, names.get(d.code, ""), flags=re.I)
        code = by_name.get(name)
        if not code or code[:3] != d.code[:3]:
            return None
        out.append(scribe.Diagnosis(code=code, description=name, eye=d.eye))
        notes.append(f"Diagnosis code {d.code} becomes {code}: {name}")
    return (out if out != list(codes) else []), notes


_ILL = re.compile(r"\w{3,}(?:opia|itis|osis|oma|opathy|phakia|emia|trophy|ectasia|plegia|pares[ie]s)|nystagmus|traction|floaters?|rosacea|diabetes|hypertension|migraine|nevus|pucker|stroke", I)


def _cut_code(what: str, note) -> list[dict]:
    m, hits = _CODE.fullmatch(what), []
    if m:
        want = m["code"].replace(".", "").upper()
        hits = [d for d in note.billing.icd10_codes if d.code.replace(".", "").upper() == want]
    elif m := _DX.fullmatch(what):
        words = [w for w in sr.words(m["a"] or m["b"]) if w not in _SMALL]
        named = any(_diseases(w) or _ILL.fullmatch(w) for w in words) or bool(_diseases(m["a"] or m["b"]))      # "the other code", "the risk diagnosis" name none
        hits = [d for d in note.billing.icd10_codes if named and all(w in sr.words(re.sub(r"\bwith(?:out| no)\b[^,;]*", " ", d.description, flags=I)) for w in words)]      # "... without macular edema" is no edema
    out = []
    for d in hits:
        still = [note.findings.assessment_text] if note.findings.assessment_text else []
        out.append(_row("Remove the diagnosis", f"{d.code} {d.description}", None, _content(note, icd10_codes=[x for x in note.billing.icd10_codes if x is not d]), notes=_still(still, "assessment")))
    return out


def _change_order_eye(what: str, eye: str, old: str | None, note, plan: _Plan) -> list[dict]:
    out = []
    for o in _orders(what, note):
        was = _eye_of(o)
        if was in ("?", eye) or old and old != was or any(x is not o and _kinds(x.title) & _kinds(o.title) and _meet(_eye_of(x), eye) for x in note.orders):
            continue                                          # the other eye has a line of its own already: two orders for one eye
        title = _swap_eye(o.title, eye) if told._EYE.search(o.title) else o.title
        if title is None:
            continue
        new = scribe.Order(kind=o.kind, title=title, eye=eye)

        def to(p, eye=eye):
            q = _swap_eye(p, eye)
            return q and _reads_as(q, eye=eye)
        text, sentence, still = plan.change(_speaks_of(o.title), _same_order(o), to)
        tail = lambda x: x.title + ("" if told._EYE.search(x.title) else _of_eye(x.eye))      # noqa: E731
        out.append(_row("Change the order", tail(o), tail(new), {**_content(note, orders=[new if x is o else x for x in note.orders]), **_plan_set(text, sentence)}, plan=sentence,
                        notes=[*_still(still), *_told_elsewhere(note, _asks_for(o.title)), *_other_eye(eye, note)], settles=[f"orders[|{new.title}"]))
    return out


def _eyes(s: str, note, plan: _Plan) -> list[dict]:
    for rx in _DRUG_EYE:
        m = rx.fullmatch(s)
        if not m:
            continue
        what, eye, old = re.sub(r"^(?:make|change|switch|put) ", "", m["what"], flags=I), _side(m["eye"]), _side(m["old"])
        if not eye or old == eye or order_eye._EYEISH.search(what) or told._EYE.search(what):
            continue

        def words(p, m, new):
            q = _swap_eye(p, new.eye)
            return q and _reads_as(q, eye=new.eye, sig=m.sig)
        out = _change_drug(what, note, plan, lambda m, eye=eye, old=old: m.model_copy(update={"eye": eye}) if m.eye not in ("NA", eye) and (not old or old == m.eye) else None, words) \
            or _change_order_eye(what, eye, old, note, plan)
        if out:
            return out
    return []


def _sigs(s: str, note, plan: _Plan) -> list[dict]:
    for rx in _DRUG_SIG:
        m = rx.fullmatch(s)
        if not m:
            continue
        what, new, old = re.sub(r"^(?:make|change) ", "", m["what"], flags=I), m["new"], m["old"]

        def swap(text):
            """The one thing it says about how often, replaced; the rest ("for one week") stays as it is."""
            found = list(told._OFTEN.finditer(text))
            if len(found) != 1 or old and not found[0][0].lower().startswith(old.lower().split(" a ")[0].split(" times")[0]) or sr.words(found[0][0]) == sr.words(new):
                return None
            rest = text[:found[0].start()] + " " + text[found[0].end():]
            if re.search(r"\b(?:awake|waking|daytime|mornings?|bedtime|nights?|evenings?|noon|meals?|hours?|hourly|days? on|as needed|prn)\b", rest, I):      # "while awake" does not go with "at bedtime"
                return None
            return text[:found[0].start()] + new + text[found[0].end():]

        def line(m):
            sig = swap(m.sig)
            return m.model_copy(update={"sig": sig}) if sig and told._clear(sig) else None
        if told._OFTEN.search(what):
            continue
        if out := _change_drug(what, note, plan, line, lambda p, m, new: (q := swap(p)) and _reads_as(q, eye=m.eye, sig=new.sig)):
            return out
    return []


def _removals(s: str, note, plan: _Plan, active) -> list[dict]:
    t = _FROM.sub("", s)
    out = []
    for rx in _CUTS_DRUG:
        if m := rx.fullmatch(t):
            out += _cut_drug(m["what"], note, plan, active)
            if rx in _CUTS:
                out += _cut_code(m["what"], note)
            break
    for rx in _CUTS_ORDER:
        if m := rx.fullmatch(t):
            keep = m.groupdict().get("keep")
            if keep and not _orders(keep, note):
                return out
            out += [r for r in _cut_order(m["what"], note, plan) if not keep or r["was"] not in {o.title for o in _orders(keep, note)}]
            break
    return out


# ---------- a note for work or school, an insurer's paper (paper_words.py): they stand in the plan as words, and signing writes them ----------
_WORK_NOTE = rf"(?:(?:the|her|his|their|that|this|any) )?(?:doctor'?s? (?!letter))?(?:(?P<whom>{paper_words._PLACE}) )?(?:note|excuse|letter|slip)(?: for (?P<whom2>{paper_words._PLACE}))?"
_INSURER = rf"(?:(?:the|her|his|their|that|this|any) )?{paper_words._AUTH}(?: request| letter| paperwork)?(?: for (?:the )?(?P<drug>[\w .%-]+?))?"
_LONG = rf"(?:for )?(?:the )?{paper_words._NUM} (?:days?|weeks?|months?)"
_UNTIL = rf"(?:until|till|through|thru) {paper_words._DATE}"
_NOTE_LONG = [re.compile(x, I) for x in (
    rf"(?:make|change) (?:it|{_WORK_NOTE}) (?:to )?(?:last )?(?P<new>{_UNTIL}){_NOW}",
    rf"(?:make|change) {_WORK_NOTE} (?:to )?(?:last )?(?P<new>{_LONG}){_NOW}",
    rf"{_WORK_NOTE} (?:is |should be |should say )(?P<new>{_UNTIL}|{_LONG}){_NOW}",
    rf"{_WORK_NOTE} (?P<new>{_UNTIL}|{_LONG}) instead")]


# what else is said of being away, going back or what is not allowed: it stays when the paper goes or changes, so the row says it
_OF_AWAY = re.compile(rf"\b(?:off|out of|away from|excused?|back to|return to|miss\w*) (?:from )?(?:{paper_words._PLACE})\b|\bstay (?:off|home|out)\b|\b(?:go|going|come|be|is|are) back\b(?! (?:in|for|to see)\b)|\blight duty\b", I)
_HOW_LONG = re.compile(rf"\b(?:until|till|through|thru)\b|\bfor (?:the next )?{paper_words._NUM} (?:day|week|month)s?\b", I)


def _any_note(words: str) -> bool:
    """"The letter" may be the one to primary care, "the note" today's note."""
    m = re.fullmatch(_WORK_NOTE, words, I)
    return bool(m) and not (m["whom"] or m["whom2"]) and not re.search(r"excuse|slip|doctor", words, I)


def _names_paper(m, p: dict) -> bool:
    """Do these words (a match of _WORK_NOTE or _INSURER, or None for "it") mean this paper?"""
    got = m.groupdict()
    if p["kind"] == "work":
        whom = got.get("whom") or got.get("whom2")
        return "drug" not in got and (not whom or paper_words._whom(whom) == p["whom"])
    if re.search(r"appeal|necessity", m[0], I) and not re.search(r"appeal|necessity", p["said"], I):
        return False                                          # "Cancel the appeal.": the plan asks for no appeal
    return "drug" in got and (not got["drug"] or sr.words(got["drug"]) == sr.words(p["drug"]) or sr.words(got["drug"]) == [*sr.words(p["drug"]), *_EYE_WORD.get(p["eye"], "").split()])


def _papers(s: str, note, day) -> list[dict]:
    from . import papers      # it has routes, so it needs main, which needs this
    text = note.findings.plan_text or ""
    there = paper_words.read(text, day)
    if not there or note.follow_up and paper_words.read(note.follow_up, day) or any(paper_words.read(o.title, day) for o in note.orders):
        return []                                             # asked for in two places: the physician looks for it by hand
    t, out = _FROM.sub("", s), []
    cut = next((m for rx in _CUTS_ORDER[:-3] + _CUTS_ORDER[-1:] if (m := rx.fullmatch(t))), None)
    if cut:
        m = re.fullmatch(_INSURER, cut["what"], I) or re.fullmatch(_WORK_NOTE, cut["what"], I)
        if _any_note(cut["what"]):
            return []
        for p in (p for p in there if m and _names_paper(m, p)):
            z = next(z for a, z in sr.sentences(text) if z > p["spans"][0][0])
            own, others = [x for x in p["spans"] if x[0] < z], [x for x in p["spans"] if x[0] >= z]
            if any(not paper_words._LIMITS.fullmatch(text[a:b].strip(" .;!\n")) for a, b in others) or cds.read(re.sub(r"\b(?:failed|because|since|after|inadequate|intoleran\w+|allerg\w+)\b.*", "", " ".join(text[a:b] for a, b in own), flags=I | re.S)).ingredients - cds.read(p["drug"] or "").ingredients:
                return []                                     # "School note. Five days.", "Prior auth for Eylea right eye, continue Avastin left eye."
            rest = text                                       # "No driving for one week." in a sentence of its own is told to the patient, too: it stays
            for a, b in sorted(own, reverse=True):
                b = a + len(text[a:b].rstrip(" .;!"))
                rest = re.sub(r"[\s,;]*(?:\b(?:and|also|plus|then)\b)?[\s,;]*$", "", rest[:a], flags=I) + "\0" + re.sub(r"^[\s,;]*(?:\b(?:and|also|plus|then)\b)?[\s,;]*", "", rest[b:], flags=I)
            out.append(_paper_row("Take out the paper", papers.label(p), None, text, rest, p, day))
    elif m := next((m for rx in _NOTE_LONG if (m := rx.fullmatch(s))), None):
        it = re.match(r"(?:make|change) it\b", s, I)
        if not it and _any_note(re.sub(r"^(?:make|change) | (?:to|last|is|should be|should say)$", "", s[:m.start("new")].strip(), flags=I).removesuffix(" to").removesuffix(" last")):
            return []
        named = [p for p in there if _names_paper(m, p)] if not it else [p for p in there if p["kind"] == "work"]
        for p in named:
            a, b = p["spans"][0]
            head = next((h for rx in paper_words._WORK if (h := rx.match(paper_words._plain(text), a))), None)
            if p["kind"] != "work" or not head or any(paper_words._AT_WORK.match(x) or x == paper_words.BACK_TODAY for x in p["limits"]) or head.groupdict().get("back"):
                return []                                     # "light duty for one week": whose length is meant?
            if p["starts"] and p["starts"] != day and day != paper_words.ANY_DAY or re.search(rf"\b(?:from (?!{paper_words._PLACE})|starting|beginning|tomorrow|next)\b", text[a:b], I):
                return []                                     # "for two days starting tomorrow": the row would lose the first day
            beside = text[:a] + " " + text[b:] + "\n" + "\n".join(x.sig or "" for x in note.medications)
            if it and _HOW_LONG.search(beside):
                return []                                     # "Patch until tomorrow. Work note for today.": which of the two is "it"?
            new = m["new"] if re.match(r"(?:for|until|till|through|thru)\b", m["new"], I) else f"for {m['new']}"
            limits = [x.group() for x in paper_words._LIMITS.finditer(text[a:b])]
            row = _paper_row("Change the paper", papers.label(p), None, text, text[:a] + ", ".join([f"{head[0]} {new}", *limits]) + re.search(r"[\s.;!]*$", text[a:b])[0] + text[b:], p, day, new)
            out.append(row)
        if len(named) > 1:
            return []                                         # two notes, and nobody said which
    return out if all(out) else []


def _paper_row(what: str, was: str, now, text: str, new: str, p: dict, day, long: str | None = None) -> dict | None:
    """The row, if the plan without or with the changed request reads as exactly that. \0 marks where the words were."""
    before = [q for q in paper_words.read(text, day) if not paper_words.same(p, q)]
    parts = []
    for part in re.split(r"(?<=[.;!?\n])", new):               # nothing left of a sentence but its stop
        if "\0" in part:
            kept = re.sub(r"\s*\0\s*", lambda m, part=part: ", " if part[:m.start()].strip(" \0") and re.match(r"\w", part[m.end():]) else "", part)
            part = kept.strip() if re.search(r"\w", kept) else ""
            part = part and (" " if parts else "") + part[:1].upper() + part[1:]
        parts.append(part)
    plan = _cut_keep("".join(parts)) or None
    after = paper_words.read(plan, day)
    mine = [q for q in after if paper_words.same(p, q)]
    if [q["said"] for q in after if q not in mine] != [q["said"] for q in before] or len(mine) != (1 if long else 0):
        return None
    a = [" ".join(text[x:y].split()).rstrip(" .;") for x, y in sr.sentences(text)]
    b = [" ".join((plan or "")[x:y].split()).rstrip(" .;") for x, y in sr.sentences(plan or "")]
    old, made = [x for x in a if x not in b], [x for x in b if x not in a]
    if not old or re.search(r"\d\.\s*(?:\d\.|$)", plan or "") or len(made) > 1 or made and not long and (len(re.findall(r"[a-z]{3,}", made[0], I)) < 2 or not told._topic(made[0], []) and not re.match(r"(?:order|start|continue|refer|call|return|patch|shield|write|do|use|keep|oct|visual field|mri)\b", made[0], I)):
        return None                                           # what is left must be a sentence of its own, not "1. 2." or "Every two weeks."
    if long and not mine[0]["days"] and re.search(rf"\d/\d|\b(?:{'|'.join(paper_words._MONTHS)})[a-z]*\.? \d", long, I):
        return None                                           # "until May 40", or a day that lies more than a hundred days away
    notes = [] if not long or mine[0]["days"] and mine[0]["sure"] else ["The signing window asks which day is the last one."]
    still = re.compile(rf"\b(?:excuse|{paper_words._PLACE} (?:note|excuse|letter|slip))\b" if p["kind"] == "work" else rf"\b{paper_words._AUTH}", I)
    others = [q["said"].rstrip(" .;") for q in before]          # another paper stays, and nobody needs to hear that
    notes += _still([x for x in b if x not in made and ((not long or _HOW_LONG.search(x)) and still.search(x) or p["kind"] == "work" and (_OF_AWAY.search(x) or paper_words._LIMITS.search(x))) and not any(o in x or x in o for o in others)])
    return _row(what, was, f"{was} {long}" if long else None, {"findings": {"plan_text": plan}}, plan=(". ".join(old), made[0] if made else None), notes=notes, settles=["plan_text", "plan[tasks]"])


def _one(sentence: str, note, active, day) -> list[dict]:
    s = " ".join(sentence.split()).strip()
    if "?" in s or not s:
        return []
    lead = _LEAD.match(s)
    sorry = bool(lead and re.search(r"sorry|actually|correction|i mean|no,", lead[0], I))
    s = s[lead.end():] if lead else s
    s = s.rstrip(" .;!,")
    if m := _TAIL.search(s):
        sorry = sorry or bool(re.search(r"sorry|actually", m[0], I))
        s = s[:m.start()]
    s = re.sub(r"\s*[,;:]\s+|\s+-+\s+", " ", s).strip()
    plan = _Plan(note.findings.plan_text)
    return (_papers(s, note, day) or _follow_up(s, note, plan) or _cup(s, note) or _stage(s, note) or _removals(s, note, plan, active) or _sigs(s, note, plan) or _eyes(s, note, plan) or _exam(s, sorry, note))


def look(body: Look, active=(), day=paper_words.ANY_DAY) -> dict:
    """One entry per sentence with the rows that fit. Any sentence that is no known correction: nothing at all, because it may say something about the others."""
    text = body.words.strip()
    if not text or len(text) > LONG:
        return {"found": []}
    said = [text[a:z].strip() for a, z in sr.sentences(text) if text[a:z].strip()]
    if len(said) > MOST:
        return {"found": []}
    found = []
    for s in said:
        rows = _one(s, body.note, active, day)
        if not rows:
            return {"found": []}
        found.append({"say": s, "rows": rows})
    return {"found": found}


@app.post("/encounters/{encounter_id}/correct")
def correct_the_note(encounter_id: UUID, body: Look, user=Depends(auth.require_role("provider")), conn=conn_for):
    """What a press on a correction would change in the note on the screen. Stores nothing."""
    e = _own_open_encounter(conn, encounter_id, user, lock=False)
    return look(body, chart_lists(conn, e["patient_id"], active_only=True)["medications"], e["date_of_service"])
