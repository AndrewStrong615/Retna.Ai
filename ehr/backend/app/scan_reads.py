"""What the physician said about today's scans, offered as the read (cycle 1, weak point 2).

A dictated "OCT macula left eye trace subretinal fluid" used to come back as an unread scan that had to be opened and typed about again. This
module finds the words; the physician looks at the scan beside the last one and presses once. Nothing here saves a read.

Two sources, and every one is shown with where it came from:
- `said`: whole clauses of the dictation that name this kind of test and one plainly named eye, and state a result.
- `exam`: the exam finding of the part of the eye the scan shows (OCT macula -> macula), for this eye, as the note holds it now.
`pick` says which of them may stand in the box already. None, whenever anything is unclear; the words are then only a button:
the eye was not named, the scan was named with a result that cannot be placed, two scans of the same kind and eye, another physician's words.
Words of an order, a condition, an earlier test, another person or a sentence that was corrected are not offered at all.
It is made of whitelists on purpose: a wording that is not known costs the physician one click, a wrong eye would cost more."""
from __future__ import annotations

import re
from uuid import UUID

from fastapi import Depends, HTTPException

from . import audit, auth, coverage, order_details, scribe_review as sr
from .main import app, conn_for

I = re.I
OCT, NERVE, MACULA = order_details.OCT, order_details.PART["92133"], order_details.PART["92134"]
FIELD = re.compile(r"\bvisual fields?\b|\bfield tests?\b|\bhvf\b|\bhumphrey\b|\bperimetry\b|\b(?:24|10|30) ?[- ] ?2\b", I)
PHOTO = re.compile(r"\b(?:photos?|photographs?|optos)\b", I)
# a test the four kinds do not cover: a sentence that names one says nothing about them
OTHER_TEST = re.compile(r"\b(?:angio\w*|octa|oct-a|icg|faf|(?:auto)?fluoresc\w*|b-?\s?scans?|a-?\s?scans?|ultraso\w*|topograph\w*|pentacam|pachymetry|biometry|mri|mra|cta?|x-?rays?|erg|specular|"
                        r"confrontation|(?:anterior segment|corneal?|angle|as)[ -]oct|gonio\w*|external photos?|slit lamp photos?)\b", I)
# words only one of the two OCTs can be about
MAC_WORDS = re.compile(r"\b(?:macula\w*|fove\w*|fluid|o?edema|cyst\w*|drusen|erm|epiretinal|srf|irf|cme|dme|ped|traction|vmt|hole|exudat\w*|retinal thick\w*|central thick\w*|dry)\b", I)
NERVE_WORDS = re.compile(r"\b(?:nerves?|rnfl|nfl|discs?|cupp\w*|cup|rims?)\b", I)
_RES = (r"(?:normal|abnormal|stable|unchanged|no change|improv\w+|better|worse\w*|progress\w*|fluid|o?edema|cyst\w*|dry|flat|thick\w*|thin\w*|drusen|erm|membrane|hole|traction|vmt|atroph\w*|ped|"
                    r"detach\w*|defects?|loss|scotomas?|arcuate|steps?|depress\w*|full|constrict\w*|enlarged|blind spot|h[ae]*morrh\w*|exudat\w*|nevus|cupp\w*|tilted|pallor|swell\w*|elevat\w*|intact|clear|clean|unremarkable|"
                    r"(?:un)?reliable|reduced|increased|decreased|srf|irf|cme|dme|disrupt\w*|within normal|same|similar|negative|positive|\d{3}|\d{2} micro\w+)")
RESULT = re.compile(rf"\b{_RES}\b", I)
PLAN = re.compile(r"\b(?:orders?|ordered|repeat\w*|schedul\w*|get|obtain|return|follow[- ]?up|next|will|we'?ll|i'?ll|let'?s|needs?|plan\w*|recommend\w*|re-?check\w*|back|book|bring|due(?! to)|pending|request\w*|refer\w*|"
                  r"should|start|stop|continue|inject\w*|observe|monitor|watch|extend|in (?:\d+|an?|one|two|three|four|five|six|seven|eight|nine|ten|twelve) (?:days?|weeks?|months?|years?))\b", I)
MONTH = r"(?:jan(?:uary)?|feb(?:ruary)?|march|april|june|july|aug(?:ust)?|sept(?:ember)?|october|nov(?:ember)?|dec(?:ember)?)"
# why a test was done is not what it showed
WHY = re.compile(r"\b(?<!negative )(?<!positive )(?:for|because|given|to (?:check|document|look|rule|monitor|evaluate|assess|see|follow))\b.*", I | re.S)
# a comparison with an earlier test ("less than last time") is part of today's result; taken out before the words are judged
THAN = re.compile(r"\b(?:compared (?:to|with)|than|since|(?:unchanged|changed?|down|up|improved|increased|decreased|reduced|stable|worse|better|different|similar|the same|same) (?:from|to|as|since|over|for)) "
                  r"(?:(?:the|her|his|their) )?(?:last|prior|previous|before|baseline|(?:in |on )?(?:" + MONTH + r"|(?:19|20)\d\d)|(?:(?:first|second|third|\w+) )?(?:injection|treatment|surgery|laser|procedure)|(?:\w+ )?\w+ (?:days?|weeks?|months?|years?)(?: ago)?)\b(?: (?:visit|time|year|month|week|exam|oct|scan|field|photos?|test|ago|(?:\w+ )?\w+ (?:days?|weeks?|months?|years?) ago))*", I)
EARLIER = re.compile(r"\b(?:last|previous\w*|prior|old|older|earlier|ago|history|had|used to|yesterday|before|outside|optometrist\w*|referr\w*|elsewhere|brought|already|"
                     r"" + MONTH + r"|(?:in|from|on|since) may|(?:mon|tues|wednes|thurs|fri|satur|sun)day|(?:19|20)\d\d)\b", I)
PAST_TENSE = re.compile(r"\b(?:was|were|showed|revealed|demonstrated|looked)\b", I)
TEST = rf"(?:{OCT.pattern}|{FIELD.pattern}|{PHOTO.pattern}|\brnfl\b)"
NOT_DONE = re.compile(rf"\b(?:no|without|not) (?:\w+ )?{TEST}|\b(?:did not|didn'?t|not (?:do|get|have|done)|never|unable|declin\w*|defer\w*|refus\w*|cancel\w*|couldn'?t|could not|can'?t|cannot|skip\w*|instead of|hold off|if)\b[^,;.]{{0,25}}?{TEST}"
                      rf"|{TEST}[^,;.]{{0,25}}?\b(?:(?:not|never|un|could ?n[o']t be|cannot be|can'?t be) ?(?:be )?(?:done|taken|obtained?|performed|available|possible|ready|back|interpretable)|unable|declined|deferred|cancell?ed|refused|broken|down today|machine)\b", I)
OTHER_PERSON = re.compile(r"\b(?:mother|mom|father|dad|sister|brother|son|daughter|wife|husband|aunt|uncle|grand\w+|cousin|friend|family|told)\b", I)
OTHER_EYE = re.compile(r"\b(?:other|fellow|contralateral|same|opposite|that|neither|either|one) (?:eye|side)s?\b|\bopposite\b|\bvice versa\b", I)
SWAP = re.compile(sr.SWAPPED.pattern + r"|\b(?:scratch|strike|cancel|forget) that\b|\bnever ?mind\b|\bmixed up\b|\bmisspoke\b|\bnot the (?:left|right)\b", I)

# An eye that is surely an eye. A bare "right" or "left" ("a little fluid left", "right at the fovea") counts only beside its opposite.
_PART = r"(?:eyes?|macula\w*|maculae|optic|nerves?|discs?|foveas?|retinas?|side)"
STRONG = re.compile(rf"\b(?P<od>od)\b|\b(?P<os>os)\b|\b(?P<ou>ou|both eyes|both (?=(?:macula\w*|nerves?|discs?|optic|fields?)\b)|bilateral(?:ly)?|each eye)\b|\b(?P<side>right|left)(?= {_PART}\b)|(?<=\bthe )(?P<side2>right|left)(?=\s*(?:$|[,;:.)])| (?:is|was|shows|has|with|looks|and|but|today|still|remains)\b)", I)
BARE = re.compile(rf"\b(?:right|left)\b(?=\s*(?:$|[,;:.)-])| (?:is|shows|has|looks|{_RES})\b)", I)
QUADRANT = re.compile(r"\b(?:right|left) (?:homonymous|hemi\w*|superior|inferior|upper|lower|half|quad\w*|field|nasal|temporal|sided)\b", I)


def _eyes(text: str, bare: bool) -> set[str] | None:
    """The eyes a clause names; None = a "right" or "left" in it cannot be told."""
    out, rest = set(), text
    for m in STRONG.finditer(text):
        w = (m["od"] or m["os"] or m["ou"] or m["side"] or m["side2"]).lower().strip()
        out |= {"OD"} if w in ("od", "right") else {"OS"} if w in ("os", "left") else {"OD", "OS"}
        rest = rest[:m.start()] + " " * (m.end() - m.start()) + rest[m.end():]
    for m in re.finditer(r"\b(?:right|left|both|ocular)\b", rest, I):
        if not (bare and BARE.match(text, m.start())):
            return None
        out.add("OD" if m[0].lower() == "right" else "OS")
    return out


def _kinds(text: str) -> set[str]:
    out = set()
    if OCT.search(text) or re.search(r"\brnfl\b", text, I):
        nerve, mac = NERVE.search(text) or NERVE_WORDS.search(text), MACULA.search(text) or MAC_WORDS.search(text)
        out |= {"oct_nerve"} if nerve and not mac else {"oct_macula"} if mac and not nerve else {"oct_macula", "oct_nerve"} if mac else {"oct"}
    if FIELD.search(text):
        out.add("visual_field")
    if PHOTO.search(text):
        out.add("fundus_photo")
    return out


def _judged(text: str) -> str:
    return THAN.sub(" ", text)


def _result(text: str) -> bool:
    return bool(RESULT.search(WHY.sub(" ", text)))


def _out(text: str) -> bool:
    """Not a statement about a test of this patient done today."""
    t = _judged(text)
    return bool(t.rstrip().endswith("?") or PLAN.search(t) or EARLIER.search(t) or NOT_DONE.search(t) or OTHER_TEST.search(t) or OTHER_PERSON.search(t) or coverage.CONDITION.search(t)
                or (PAST_TENSE.search(t) and not re.search(r"\btoday(?:'s)?\b|\bthis (?:morning|afternoon)\b", t, I)))


def _place(s: str) -> dict[str, str] | None:
    """{eye: the words about it} for a sentence whose every part names exactly one eye, or that is about both alike. None = cannot be placed."""
    if OTHER_EYE.search(s) or QUADRANT.search(s):
        return None
    parts = sr.clauses(s)
    both = _eyes(s, True)
    if not both:                       # no eye at all, or one that cannot be told
        return None
    strong = {e for m in STRONG.finditer(s) for e in [(m["od"] or m["os"] or m["side"] or m["side2"] or "").lower()[:1]] if e}
    if re.search(STRONG.pattern, s, I) and any(m["ou"] for m in STRONG.finditer(s)):
        return None if strong or re.search(r"\b(?:right|left)\b", s, I) else {"OD": s, "OS": s}
    if len(both) == 1:
        return {e: s for e in both} if _eyes(s, False) else None
    found: list[list] = []             # [eye, start, end]
    prefix = True                      # "right eye dry, left eye fluid": what follows without an eye belongs to the one before
    for n, (a, b) in enumerate(parts):
        c = s[a:b]
        eyes = _eyes(c, True)
        if eyes is None or len(eyes) > 1:
            return None
        res = RESULT.search(c)
        if eyes:
            if not res or any(f[0] in eyes for f in found):
                return None
            at = next(m.start() for m in re.finditer(r"\b(?:od|os|right|left)\b", c, I))
            prefix = prefix and at < res.start()
            found.append([*eyes, a, b])
        elif found:
            if not prefix:
                return None
            found[-1][2] = b
        elif res:                      # a result before any eye: whose?
            return None
    return {e: s[a:b] for e, a, b in found} if len(found) == 2 else None


def _trim(text: str) -> str:
    text = re.sub(r"^\W*(?:(?:and|but|while|whereas)\b\W*)?", "", text)
    text = re.sub(r"(?:[\s,;:.-]+(?:and|but|so|while|whereas)?)+$", "", text)
    return text[:1].upper() + text[1:]


def dictated(transcript: str, kinds: set[str]) -> list[dict]:
    """Every statement about a test of today: {kind, eyes: {eye: words} | None (cannot be placed), text, result}. `kinds` = the kinds of scan
    on file today: "OCT" alone means the one OCT there is."""
    text = coverage.physician_words(transcript)
    spans = [text[a:b] for a, b in sr.sentences(text)]
    out: list[dict] = []
    chain: tuple[str, set] | None = None          # after "OCT macula today." the next sentences may each give one eye
    for n, whole in enumerate(spans):
        s, named = whole, _kinds(whole)
        if named:
            chain = None
            for a, b in sr.clauses(whole)[1:]:                    # "stable today, repeat in four months": the first part is a result
                if PLAN.search(_judged(whole[a:b])) or _out(whole[a:b]) and not re.search(r"\b(?:right|left|both|od|os|ou|eyes?)\b", whole[a:], I):
                    s = whole[:a] if _kinds(whole[:a]) and _result(whole[:a]) and not _out(whole[:a]) else whole
                    break
            if "oct" in named:
                octs = {k for k in kinds if k.startswith("oct_")}
                named = named - {"oct"} | (octs if len(octs) == 1 else {"oct_macula", "oct_nerve"})
        later = " ".join(spans[n + 1:n + 2])
        taken_back = SWAP.search(whole) or SWAP.search(later)
        doubted = any(SWAP.search(t) and (_kinds(t) or sr.SIDE.search(t)) for t in spans[n + 2:])      # "actually, that was the left eye", further on
        if named:
            result = _result(s)
            if _out(s):                                           # not offered; but the exam does not stand in for a result that was said and not understood
                out += [{"kind": k, "eyes": None, "text": "", "result": None} for k in named if result and not PLAN.search(_judged(s))]
                continue
            if taken_back:
                out += [{"kind": k, "eyes": None, "text": "", "result": True} for k in named]      # something was said and corrected: nothing is filled in
                continue
            eyes = _place(s) if result and len(named) == 1 and not doubted else None
            if "visual_field" in named and re.search(r"\bfull\b", s, I) and not re.search(r"\b(?:hvf|humphrey|perimetry|24|30|10|today|test)\b", s, I):
                eyes = None                                          # may be the confrontation test of the exam
            named_eyes = _eyes(s, True) or set()
            out += [{"kind": k, "eyes": eyes, "text": s, "result": result, "about": named_eyes} for k in named]
            if len(named) == 1 and (not result or eyes and len(eyes) == 1):
                chain = (next(iter(named)), set(eyes or ()))
        elif chain:
            k, seen = chain
            own = {"oct_macula": MAC_WORDS, "oct_nerve": NERVE_WORDS, "visual_field": re.compile(r"\b(?:full|defects?|arcuate|scotomas?|steps?|constrict\w*|depress\w*)\b", I)}.get(k)
            eyes = _place(s) if own and own.search(s) and _result(s) and re.match(r"\W*(?:the |and )?(?:right|left|od|os)\b", s, I) else None
            if not eyes or len(eyes) > 1 or set(eyes) & seen or _out(s) or taken_back or doubted or _elsewhere(k, s):
                chain = None
                continue
            out.append({"kind": k, "eyes": eyes, "text": s, "result": True, "about": set(eyes)})
            chain = (k, seen | set(eyes))
    return out


def _elsewhere(kind: str, s: str) -> bool:
    """A sentence without the test's name that speaks of another part of the exam."""
    own = {"oct_macula": {"macula"}, "oct_nerve": {"optic_nerve"}, "visual_field": {"visual_fields"}}[kind]
    return any(rx.search(s) for k, rx in sr.STRICT_RE.items() if k not in own) or bool(re.search(r"\b(?:vision|acuity|pressures?|iop|pain|20/\d+)\b", s, I))


PARTS = {"oct_macula": ["macula"], "oct_nerve": ["optic_nerve"], "visual_field": [], "fundus_photo": ["optic_nerve", "macula", "vessels", "periphery"], "outside_report": []}
WORDS = {"macula": "Macula", "optic_nerve": "Optic nerve", "vessels": "Vessels", "periphery": "Periphery"}


def _exam(kind: str, eye: str, now: dict, draft: dict) -> list[dict]:
    """The note's findings for the part this scan shows. A finding the review holds open for its eye or its words is left out until the
    physician has changed it."""
    drafted, out = draft.get("findings") or {}, []
    flagged = {i.get("field"): i.get("kind") for i in draft.get("review") or [] if i.get("kind") in ("laterality", "contradiction", "unsupported", "uncertain")}
    for part in PARTS[kind]:
        for e in ("od", "os") if eye == "OU" else (eye.lower(),) if eye in ("OD", "OS") else ():
            f = f"{part}_{e}"
            quotes = " ".join(q["quote"] for q in draft.get("evidence") or [] if q.get("field") == f)
            wrong_eye = sr.sides(quotes) and e.upper() not in sr.sides(quotes)
            out.append({"field": f, "label": WORDS[part] + ({"od": " right eye", "os": " left eye"}[e] if eye == "OU" else ""),
                        "text": now.get(f) or None, "drafted": drafted.get(f) or None, "held": f in flagged or bool(wrong_eye)})
    return out


def offers(studies: list[dict], transcript: str, now: dict, draft: dict, mine: bool = True) -> list[dict]:
    """For each scan of the visit: {study_id, said: [words], maybe: [words], exam: [...], pick: 'said' | 'exam' | None}."""
    today = {s["kind"] for s in studies}
    lines = dictated(transcript, today)
    out = []
    for s in studies:
        eye, kind = s["eye"], s["kind"]
        about = [x for x in lines if x["kind"] == kind]
        said, maybe, unclear, done, lost = [], [], False, False, False
        for x in about:
            if x["result"] is None:
                lost = True
            elif not x["result"]:
                done = done or not x["about"] or eye in x["about"] or eye == "OU"
                continue
            if x["eyes"] and eye in x["eyes"]:
                said.append(_trim(x["eyes"][eye]))
            elif eye == "OU" and x["eyes"]:
                (said if set(x["eyes"]) == {"OD", "OS"} else maybe).append(_trim(x["text"]))
            elif eye == "OU" and x["text"] and not re.search(r"\b(?:right|left|od|os)\b", x["text"], I):
                said.append(_trim(x["text"]))                # one test of both eyes, and no eye was named
            elif not x["eyes"]:
                unclear = True
                if x["text"] and (eye not in ("OD", "OS") or not sr.sides(x["text"]) or eye in sr.sides(x["text"])):
                    maybe.append(_trim(x["text"]))
        exam = _exam(kind, eye, now, draft)
        alone = sum((o["kind"], o["eye"]) == (kind, eye) for o in studies) == 1 and not (eye != "OU" and any(o["kind"] == kind and o["eye"] == "OU" for o in studies))
        pick = None
        if mine and alone and eye in ("OD", "OS", "OU") and not unclear and not maybe:
            if said:
                pick = "said"
            elif done and not lost and kind == "oct_macula" and exam and all(x["text"] and (not x["held"] or x["text"] != x["drafted"]) for x in exam):
                pick = "exam"                                # "OCT macula done today": what was described of the macula is what the scan was read for
        out.append({"study_id": s["study_id"], "said": list(dict.fromkeys(said)), "maybe": list(dict.fromkeys(maybe)), "exam": exam, "pick": pick})
    return out


@app.get("/encounters/{encounter_id}/scan-words")
def scan_words(encounter_id: UUID, user=Depends(auth.require_role("provider")), conn=conn_for):
    """This visit's scans that nobody has read, each with the words the physician already said about it. Reads nothing into the record."""
    e = conn.execute("SELECT encounter_id, patient_id, provider_id, status, date_of_service FROM encounters WHERE encounter_id = %s", (encounter_id,)).fetchone()
    if not e:
        raise HTTPException(404, "encounter not found")
    audit.read(conn, "encounters", [e], "encounter_id")
    studies = conn.execute("SELECT s.study_id, s.kind, s.eye, s.read_revision FROM imaging_studies s WHERE s.encounter_id = %s AND EXISTS (SELECT 1 FROM imaging_instances i "
                           "WHERE i.study_id = s.study_id AND i.status = 'stored') ORDER BY s.created_at", (encounter_id,)).fetchall() if e["status"] != "cancelled" else []
    notes = conn.execute("SELECT DISTINCT ON (kind) note_id, version, kind, transcript, content FROM notes WHERE encounter_id = %s ORDER BY kind, version DESC", (encounter_id,)).fetchall()
    audit.read(conn, "notes", notes, "note_id")
    by = {n["kind"]: n for n in notes}
    draft = by.get("ai_draft")
    now: dict = {}
    if draft:
        now = draft["content"].get("findings") or {}
        working = conn.execute("SELECT draft_id, content FROM physician_drafts WHERE encounter_id = %s AND source_draft_version = %s ORDER BY revision DESC LIMIT 1",
                               (encounter_id, draft["version"])).fetchone() if e["status"] not in ("signed", "billed") else None
        if working:
            now = audit.read(conn, "physician_drafts", [working], "draft_id")[0]["content"].get("findings") or now
        elif by.get("signed"):
            now = by["signed"]["content"].get("findings") or now
    mine = str(e["provider_id"]) == user["sub"] and "amendment" not in by          # an amendment may say that the words were wrong
    said = offers(studies, (draft or {}).get("transcript") or "", now, (draft or {}).get("content") or {}, mine)
    code = ((by.get("signed") or draft or {}).get("content") or {}).get("billing") or {}
    treated = {eye for p in code.get("procedures") or [] for m in p.get("modifiers") or [] for eye in {"RT": ["OD"], "LT": ["OS"], "50": ["OD", "OS"]}.get(m, [])}
    return {"encounter_id": encounter_id, "patient_id": e["patient_id"], "status": e["status"], "date_of_service": e["date_of_service"], "draft_version": draft and draft["version"],
            "treated": sorted(treated), "studies": [{**o, "kind": s["kind"], "eye": s["eye"]} for s, o in zip(studies, said) if s["read_revision"] is None]}
