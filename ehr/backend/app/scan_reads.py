"""What the physician said about today's scans, offered as the read (cycle 1, weak point 2).

A dictated "OCT macula left eye trace subretinal fluid" used to come back as an unread scan that had to be opened and typed about again. This
module finds the words; the physician looks at the scan beside the last one and presses once. Nothing here saves a read.

Words may STAND in the box of a scan (`pick`) only when the whole dictation about that kind of scan was understood:
- `said`: a sentence that names the test, in which every single word is known (VOCABULARY below), with the eye in a plain place. One word that
  is not known ("baseline", "her twin", "the treated eye", "except") and the sentence is only a button.
- `exam`: nothing was said about the scan but that it was done ("OCT macula done today"); then the macula finding of the note, for the same eye.
- and nothing said afterwards takes it back, adds to it or doubts it (`_upset`).
Everything else that may be about the scan is a button that shows the words (`maybe`); words of an order, an earlier scan, another person, or
a sentence that was corrected are not offered at all. When a wording is missing, add WORDS to the vocabulary; never relax "every word is known":
the first version refused known-bad words instead, and a reviewer filled 237 of 479 boxes wrongly (tests/test_scan_reads.py keeps the worst).
An unknown wording costs the physician one press. Words about the wrong eye would cost more."""
from __future__ import annotations

import re
from uuid import UUID

from fastapi import Depends, HTTPException

from . import audit, auth, coverage, scribe_review as sr
from .main import app, conn_for

I = re.I
_set = lambda s: frozenset(s.split())

# ---------- the known words ----------
LINK = _set("the a an of in on at to is are and with shows show showing demonstrates reveals has there both also okay ok so now looking reviewed confirms confirming her his today today's this visit scan scans")
AMOUNT = _set("no not without trace small tiny large mild moderate severe minimal slight slightly few some more less only very mostly mildly markedly significant significantly definite new residual "
              "persistent recurrent chronic good early advanced evidence any superior inferior nasal temporal superiorly inferiorly nasally temporally superotemporal inferotemporal superonasal inferonasal "
              "central centrally peripheral remains still continued continues looks appears completely nearly almost average quality signal two three four gone pocket pockets amount degree shallow focal subtle early dense scattered intermediate involving minus")
RESULT = _set("normal abnormal stable unchanged change changes improved improving improvement better worse worsened worsening increased increasing decreased decreasing reduced resolved resolving negative limits")
FINDINGS = {
    "oct_macula": _set("dry wet flat fluid srf irf edema oedema cystoid cystic cyst cysts drusen erm membrane traction vma vmt vitreomacular adhesion hole holes pseudohole lamellar ped detachment atrophy atrophic "
                       "thick thickened thickening thin thinned thinning microns exudate exudates exudation cnv shrm schisis scar disruption cme dme wrinkling"),
    "oct_nerve": _set("thin thinned thinner thinning thick thickened thickening borderline swelling swollen edema microns progression loss defect defects"),
    "visual_field": _set("full arcuate step scotoma scotomas defect defects depression depressed constriction constricted loss progression nonspecific clear reliable unreliable"),
    "fundus_photo": _set("nevus drusen hemorrhage hemorrhages haemorrhage haemorrhages microaneurysm microaneurysms exudate exudates atrophy scar scars pallor cupping retinopathy flat clear holes tears hole tear membrane"),
}
AROUND = {   # words that say where or what, and are no result by themselves
    "oct_macula": _set("macula macular fovea foveal center subfield cst thickness retina retinal subretinal intraretinal epiretinal subfoveal parafoveal extrafoveal perifoveal pigment epithelial epithelium rpe layer layers "
                       "ellipsoid zone outer inner contour geographic choroidal full soft hard hyperreflective material um neovascular"),
    "oct_nerve": _set("nerve nerves optic disc discs rnfl nfl fiber layer layers gcc gcl ganglion cell rim cup thickness quadrant quadrants um cutoff outside within"),
    "visual_field": _set("field fields visual test md psd ght paracentral generalized diffuse fixation false positives losses blind spot outside within"),
    "fundus_photo": _set("fundus retina retinal optic nerve disc discs macula macular vessels choroidal diameter diameters cotton wool spots dot blot diabetic laser prp posterior pole pigmented size"),
}
EXTRA = {"oct_macula": _set("within"), "oct_nerve": _set("green yellow red"), "visual_field": frozenset(), "fundus_photo": _set("documents show")}
VOCABULARY = {k: LINK | AMOUNT | RESULT | FINDINGS[k] | AROUND[k] | EXTRA[k] for k in FINDINGS}
DONE = _set("the a an of in on is are was were and both today today's this visit i we have been done taken performed obtained completed acquired captured okay ok so reviewed scan scans")

# ---------- which test a sentence names ----------
OCT = re.compile(r"\b(?:oct|optical coherence tomography)\b", I)
MACULA = re.compile(r"\b(?:macul\w*|mac|fove\w*|subfoveal|subretinal|intraretinal|epiretinal|srf|irf|erm|ped|cme|dme|cnv|drusen|vmt|vma|fluid|cyst\w*|hole|pseudohole|subfield|cst)\b", I)
NERVE = re.compile(r"\b(?:nerves?|rnfl|nfl|discs?|gcc|gcl|ganglion)\b", I)
FORMAL_FIELD = re.compile(r"\b(?:hvf|humphrey|perimetry|(?:24|30)\s?-\s?2|field tests?)\b(?:[ ,]*(?:hvf|visual fields?|fields?|(?:24|30|10)\s?-\s?2)\b)*", I)
FIELD_TODAY = re.compile(r"\bvisual field(?: test)?,? (?:today|shows|done)\b", I)      # one test on a machine; "visual fields full" is said of the exam at the chair
FIELD = re.compile(FORMAL_FIELD.pattern + r"|\bvisual fields?\b", I)
FUNDUS_PHOTO = re.compile(r"\b(?:(?:color )?(?:fundus|disc|optos|retinal) (?:photos?|photographs?|photography)|optos)\b", I)
PHOTO = re.compile(r"\b(?:photos?|photographs?|photography|optos)\b", I)
NAMES = {"oct_macula": re.compile(r"\boct(?: scans?)?(?: of the| of| the)? (?:maculae?|macular|mac)\b|\b(?:macular?|mac) oct\b|\boct\b|\boptical coherence tomography\b", I),
         "oct_nerve": re.compile(r"\boct(?: scans?)?(?: of the| of| the)? (?:optic )?(?:nerves?|discs?|rnfl)\b|\b(?:optic )?(?:nerve|disc|rnfl) oct\b|\boct\b|\brnfl\b", I),
         "visual_field": FIELD, "fundus_photo": FUNDUS_PHOTO}

# ---------- eyes ----------
# An eye that is surely an eye. A bare "right" or "left" ("a little fluid left", "right at the fovea") only counts beside its opposite.
_PART = r"(?:eyes?|macula\w*|optic|nerves?|discs?|foveas?|retinas?)"
STRONG = re.compile(rf"\b(?P<od>od)\b|\b(?P<os>os)\b|\b(?P<ou>ou|both eyes|both (?=(?:macula\w*|nerves?|discs?|optic|fields?)\b)|bilateral(?:ly)?|each eye)\b"
                    rf"|\b(?P<side>right|left)(?: eyes?\b| (?={_PART}\b))|\b(?<=\bthe )(?P<side2>right|left)(?=\s*(?:$|[,;:.)])| (?:is|shows|has|with|looks|and|but|today|still|remains)\b)", I)
OTHER_EYE = re.compile(r"\b(?:other|fellow|contralateral|same|opposite|that|either|one|treated|injected|good|bad|better|worse|first|second|operated) (?:eye|side)\b|\bvice versa\b|\b(?:re|le|[rl] eye|o(?:\.\s?|\s)[ds])\b", I)

# ---------- time ----------
MONTH = r"(?:january|february|march|april|may|june|july|august|september|october|november|december)"
# a comparison with an earlier test ("less than last time") is part of today's result
THAN = re.compile(r"\b(?:(?:compared|as compared) (?:to|with)|than|since|(?:unchanged|changes?|changed|down|up|improved|improvement|increased|decreased|reduced|stable|worse|better|similar|the same|same) (?:from|to|as|since|compared to|compared with)) "
                  r"(?:(?:at |in |on )?(?:the |her |his )?(?:last|prior|previous) (?:visit|time|year|month|week|exam|oct|scan|field|photos?|test|injection)|baseline|" + MONTH + r"|(?:19|20)\d\d"
                  r"|(?:the )?(?:last |first |second |third )?(?:injection|treatment|surgery|laser)(?: (?:\w+ )?(?:days?|weeks?|months?|years?) ago)?"
                  r"|(?:a|an|one|two|three|four|five|six|eight|nine|ten|twelve|\d+) (?:days?|weeks?|months?|years?) ago)\b", I)
PLANNED = re.compile(r"^\W*(?:plan\b\W*)?(?:(?:and|so|then|we|i|will|we'll|i'll|let's|please|to) )*(?:order|repeat|return|rtc|follow[- ]?up|follow|recheck|re-check|schedule|get|obtain|see (?:you|her|him|them|back|again|in)|continue|consider|observe|monitor|inject|treat|extend|start|bring|come|back)\b", I)
PLAN_LABEL = re.compile(r"^\W*(?:plan|recommendations?)\b", I)
CONCLUSION = re.compile(r"^\W*(?:assessment|impression|diagnos[ie]s|plan|a/?p)\b", I)
EARLIER = re.compile(r"\b(?:last|previous\w*|prior|old|older|ago|history|had|used to|yesterday|before|outside (?!normal)|optometrist\w*|elsewhere|brought|baseline|comparison|initial|dated|records?|" + MONTH + r"|(?:19|20)\d\d|\d+/\d+)\b", I)
OTHER_TEST = re.compile(r"\b(?:angio\w*|octa|oct-a|icg|faf|(?:auto)?fluoresc\w*|b-?\s?scans?|a-?\s?scans?|ultraso\w*|topograph\w*|pentacam|biometry|mri|mra|ct|x-?rays?|erg|confrontation|gonio\w*"
                        r"|anterior|cornea\w*|angle|lids?|eyelid|iris|pterygium|conjunctiva\w*|external|slit lamp|bleb|o'?clock)\b", I)
NOT_DONE = re.compile(r"\b(?:\w+n't|not (?:yet |been )?(?:done|taken|obtained|performed|available|needed|read|reviewed|in|looked)|(?:no|not|without)(?= (?:new |repeat |separate )?(?:oct|hvf|visual field|fundus photo)\b)|(?:declin\w*|refus\w*|forgot|missing|unable|cancel\w*|defer\w*|skip\w*|check|want|do|perform|need|needs|order\w*|please|every|if|unless|might|may|could|should|would|whether|consider|question|rule out|r/o)"
                      r"(?= (?:\w+ ){0,3}?(?:oct|hvf|visual field|fields?|photos?)\b)|tomorrow|next (?:visit|time|week|month)|every visit|rule out|r/o)", I)
PERSON = re.compile(r"\b(?:mother|mom|father|dad|sister|brother|son|daughter|wife|husband|partner|aunt|uncle|niece|nephew|cousin|twin|friend|family|told|says?|said|they|patient|pt|per|specialist|dr|doctor|resident|hospital|clinic|complains|notes|risks?)\b", I)

# ---------- what is said afterwards ----------
TAKEN_BACK = re.compile(sr.CORRECTION.pattern + r"|\b(?:other way|revers(?:e|ed) (?:that|those|the)|swap\w*|flip(?:ped)?|backwards|(?:scratch|strike|cancel|forget|delete|ignore|disregard|change|check|take) that|disregard|never ?mind|mix(?:ed)? (?:up|them)|"
                        r"mis(?:spoke|read|said|take\w*)|oops|excuse me|hold on|wrong|i (?:said|meant)|i should say|edit|correction|corrected|typo|i had the|i disagree|should be (?:the )?(?:left|right|od|os)|(?:that|this|it)(?: i|'?)s (?:the )?(?:left|right|od|os)|"
                        r"that was|not (?:the )?(?:left|right|od|os)|closer look|second look|(?:left|right) eye that is)\b|^\W*no\b(?:\W*$|[.,]? (?:the )?(?:left|right|od|os)\b)", I)
GOES_ON = re.compile(r"^\W*(?:that|this|it|its|it's|there|there's|but|except|however|though|although|no|not|also|still|and|or|yes|yeah|on (?:the|closer)|i|the scan|scan|images?)\b", I)
JUST_AN_EYE = re.compile(r"^\W*(?:(?:yes|yeah|no|the|on|in|of|for|oh|uh|um|okay|well|make|it|its|it's|that|that's|this|say|is|was|be|should|all|just|only|both|rather|mean|sorry|and|also|same)\W+)*(?:right|left|od|os|ou|both)(?: eyes?| side)?\W*$", I)
STRUCTURE = re.compile(r"\b(?:lids?|cornea\w*|conj\w*|chamber|iris|lens|cataracts?|vitre\w*|macula\w*|retina|nerves?|discs?|vessels?|periphery|pupils?|vision|acuity|pressures?|iop|exam)\b", I)
SPECIFIC = {"oct_macula": re.compile(r"\b(?:fluid|srf|irf|o?edema|cyst\w*|erm|traction|vmt|ped|cnv|schisis|exudat\w*|detachment|dry|wet|hole)\b", I),
            "oct_nerve": re.compile(r"\b(?:thin\w*|rnfl|swelling|borderline)\b", I),
            "visual_field": re.compile(r"\b(?:arcuate|step|scotomas?|defects?|depression|constrict\w*|full)\b", I),
            "fundus_photo": re.compile(r"\b(?:h[ae]*morrhages?|nevus|exudates?|microaneurysms?)\b", I)}
SCAN_WORD = re.compile(r"\b(?:scans?|images?|oct|signal|artifacts?|it|read)\b", I)


def _eyes(text: str, bare: bool = False) -> list[tuple[str, int, int]] | None:
    """Every eye named: [(eye, start, end)]. None = a "right" or "left" that cannot be told."""
    out = [({"od": "OD", "right": "OD", "os": "OS", "left": "OS"}.get((m["od"] or m["os"] or m["side"] or m["side2"] or "").lower(), "OU"), m.start(), m.end()) for m in STRONG.finditer(text)]
    for m in re.finditer(r"\b(?:right|left|both)\b", text, I):
        if any(a <= m.start() < b for _, a, b in out):
            continue
        if not bare or m[0].lower() == "both":
            return None
        out.append(("OD" if m[0].lower() == "right" else "OS", m.start(), m.end()))
    return sorted(out, key=lambda e: e[1])


def _names(text: str) -> set[str]:
    out = set()
    if OCT.search(text) or re.search(r"\brnfl\b", text, I):
        nerve, mac = NERVE.search(text), MACULA.search(text)
        out |= {"oct_macula", "oct_nerve"} if nerve and mac else {"oct_nerve"} if nerve else {"oct_macula"} if mac else {"oct"}
    if FIELD.search(text) or re.search(r"\bfields\b", text, I):
        out.add("visual_field")
    if PHOTO.search(text):
        out.add("fundus_photo")
    return out


def _compared(text: str) -> str:
    """The text with "less than last time" taken out; "unchanged since March" is a result and stays one."""
    return THAN.sub(lambda m: " stable " if re.search(r"same|similar|stable|unchang|chang|improv|better|worse|creas|reduc", m[0], I) else " ", text)


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W\d_]+(?:'[^\W\d_]+)?|\d+(?:\.\d+)?|[^\w\s,;:.()'-]|/", text.lower())


def _known(text: str, kind: str, words=None) -> bool:
    """Is every word of it (test name, eyes and comparisons aside) known? One that is not, and nothing is filled in."""
    voc = words or VOCABULARY[kind]
    return all(w in voc or w[0].isdigit() and words is None for w in _words(text))


def _bare(text: str, kind: str) -> str:
    """The text without the name of the test, the eyes and the comparisons."""
    t = NAMES[kind].sub(" ", _compared(text))
    return re.sub(r"\b(?:right|left)\b", " ", STRONG.sub(" ", t), flags=I)


def _finds(text: str, kind: str) -> bool:
    """Does it state a result (not only a place, an amount or a time)?"""
    t = _bare(text, kind)
    return any(w in FINDINGS[kind] or w in RESULT for w in _words(t)) or bool(re.search(r"\b(?:thickness|subfield|cst|average)\b\D{0,12}\d{2,3}\b", t, I))


NEGATION = re.compile(r"\b(?:no|not|without|negative|resol\w+|less|any)\b", I)


def _place(s: str, kind: str, header: bool = False) -> dict[str, str] | None:
    """{eye: the words about it}, for a sentence of known words only. {"": s} = no eye was named. None = cannot be placed."""
    eyes = _eyes(s, bare=True)
    if eyes is None:
        return None
    named = [e for e, _, _ in eyes]
    name = NAMES[kind].search(s)
    if not named:
        return {"": s}
    if len(named) == 1:
        if _eyes(s) is None:           # one bare "left": an eye, or what is left?
            return None
        first = sr.clauses(s)[0]       # the test stands in the first part, so nothing before it was about something else
        if not header and not (name and name.start() < first[1]):
            return None
        return {"OD": s, "OS": s} if named == ["OU"] else {named[0]: s}
    if len(named) != 2 or set(named) != {"OD", "OS"}:
        return None
    (e1, a1, _), (e2, a2, z2) = eyes
    if not header and not (name and name.start() < a2):
        return None
    before = re.sub(r"\b(?:the|in|on)\s*$", "", s[:a1], flags=I)
    if not _finds(before, kind) and _finds(s[z2:], kind) and _finds(s[a1:a2], kind):       # "right eye dry, left eye fluid"
        gap = re.sub(r"\bthe\s*$", "", s[a1:a2], flags=I)
        joined = re.search(r"(?:[,;:.]|\b(?:and|but|while|whereas))\s*$", gap, I)
        if re.search(r"\b(?:in|on|of|for)\s*$", gap, I) or not joined and (re.search(r"[,;]", gap) or _eyes(s) is None):
            return None
        return {e1: s[a1:a2], e2: s[a2:]}
    parts = [(a, b) for a, b in sr.clauses(s)]                                             # "dry in the right eye and fluid in the left eye"
    if len(parts) != 2 or not (a1 < parts[1][0] <= a2) or not all(_finds(s[a:b], kind) for a, b in parts):
        return None
    one, two = s[:parts[0][1]], s[parts[1][0]:]
    if NEGATION.search(one) and re.search(r"\b(?:and|or)\b", s[parts[0][1]:parts[1][0]] + two[:4], I) and not NEGATION.search(two):
        return None                                                                        # "no fluid right and edema left": is the edema denied too?
    return {e1: one, e2: two}


def _tail(s: str, kind: str) -> str:
    """The sentence without a plan at its end ("stable today, repeat in four months"). Only a tail that is nothing but a plan is cut."""
    for a, b in sr.clauses(s)[1:]:
        rest = s[a:]
        if PLANNED.match(rest):
            eyes, own = _eyes(rest), _eyes(s[:a])
            other = eyes is None or own is None or {e for e, _, _ in eyes} - {"OU"} - {e for e, _, _ in own}
            if re.search(r"\b(?:but|except|however|though|while|whereas)\b\W*$", s[:a], I) or other or SPECIFIC[kind].search(rest) or re.search(r"\b(?:if|unless|except|but)\b", rest, I):
                return s
            return s[:a]
    return s


def _trim(text: str) -> str:
    text = re.sub(r"^\W*(?:(?:and|but|while|whereas)\b\W*)?", "", text)
    while True:                        # one pass per word, no backtracking: a long run of dashes must not hang the server
        cut = text.rstrip(" \t\r\n,;:.-")
        cut = next((cut[:-len(w)] for w in (" and", " but", " so", " while", " whereas", " in", " on", " the") if cut.lower().endswith(w)), cut)
        if cut == text:
            return text[:1].upper() + text[1:]
        text = cut


def _offerable(s: str) -> bool:
    """May the words be offered as a button? Not an order, an earlier or missing scan, another test or person, a question."""
    t = _compared(s)
    return not (t.rstrip().endswith("?") or PLANNED.search(t) or EARLIER.search(t) or NOT_DONE.search(t) or OTHER_TEST.search(t) or PERSON.search(t) or coverage.CONDITION.search(t))


def dictated(transcript: str, kinds: set[str]) -> dict[str, dict]:
    """For each kind of scan on file: {said: [{eye: words}], maybe: [sentence], done: eyes it was said to be done for, unclear: bool}."""
    text = coverage.physician_words(transcript or "")
    spans = [text[a:b].strip() for a, b in sr.sentences(text)]
    out = {k: {"said": [], "maybe": [], "done": set(), "unclear": False} for k in kinds}
    end = next((n for n, t in enumerate(spans) if CONCLUSION.match(t)), len(spans))          # from here on: assessment and plan
    plan = next((n for n, t in enumerate(spans) if PLAN_LABEL.match(t)), len(spans))
    back = [n for n, t in enumerate(spans) if TAKEN_BACK.search(t) or JUST_AN_EYE.match(t)]
    last_back = back[-1] if back else -1
    octs = {k for k in kinds if k.startswith("oct_")}
    used: set[int] = set()
    # the last sentence before the assessment that states something only this scan (or the exam of its part, then named) shows
    on = {k: max((n for n, t in enumerate(spans[:end]) if SPECIFIC[k].search(t) and not STRUCTURE.search(t) and not PLANNED.match(t) and not _names(t) - {k, "oct"}), default=-1) for k in kinds}
    scan_words = max((n for n, t in enumerate(spans[:end]) if SCAN_WORD.search(t)), default=-1)
    for n, whole in enumerate(spans):
        named = _names(whole)
        if "oct" in named:
            named = named - {"oct"} | (octs if len(octs) == 1 else {"oct_macula", "oct_nerve"})
        named &= kinds
        if not named or n in used:
            continue
        kind = next(iter(named)) if len(_names(whole)) == 1 and len(named) == 1 else None
        if n >= plan or PLANNED.match(whole) and not re.search(r"\btoday\b|\bshow", whole, I):       # an order for later says nothing about today's scan
            continue
        if TAKEN_BACK.search(whole) or n + 1 in back:                                         # corrected at once: not offered at all
            for k in named:
                out[k]["unclear"] = True
            continue
        if kind:
            o, s = out[kind], _tail(whole, kind)
            plain = NAMES[kind].search(s) and not NOT_DONE.search(s) and not OTHER_EYE.search(s) and not s.endswith("?") and (kind != "visual_field" or FORMAL_FIELD.search(s) or FIELD_TODAY.search(s))
            if "oct" in _names(whole) and re.search(r"\b(?:superior\w*|inferior\w*|quadrants?|borderline)\b" if kind == "oct_macula" else r"\b(?:nasal\w*|temporal\w*|central\w*|edema)\b", s, I):
                plain = None                                                                  # "OCT shows superior thinning": of the nerve, though only a macula scan is on file
            bare = re.sub(r"\bright\b|\bleft\b", " ", STRONG.sub(" ", NAMES[kind].sub(" ", s)), flags=I)
            if plain and _known(bare, kind, DONE):                                            # "OCT macula done today both eyes"
                eyes = _eyes(s)
                if eyes is None or not _words(bare) and not s:
                    o["unclear"] = True
                    continue
                o["done"] |= {e for e, _, _ in eyes} or {""}
                m, seen = n + 1, set()                                                        # and then "Right eye dry. Left eye trace fluid."
                while m < end and re.match(r"\W*(?:the |and )*(?:on the |in the )?(?:right|left|od|os)\b", spans[m], I) and not JUST_AN_EYE.match(spans[m]) and not STRUCTURE.search(re.sub(r"\bretinal\b", "", spans[m])):
                    got = _place(spans[m], kind, header=True) if _known(_bare(spans[m], kind), kind) and _finds(spans[m], kind) else None
                    if not got or "" in got or set(got) & seen:
                        o["unclear"] = o["unclear"] or bool(SPECIFIC[kind].search(spans[m]))
                        break
                    o["said"].append(got); used.add(m); seen |= set(got); m += 1
                if _upset(spans, m, on[kind]) or last_back >= m or (not seen and scan_words >= m):
                    o["unclear"] = True
                continue
            if plain and _finds(s, kind) and _known(_bare(s, kind), kind) and not _names(_bare(s, kind).replace("fields", "")) & {"oct", "oct_nerve" if kind == "oct_macula" else "oct_macula"}:
                got, m, seen = _place(s, kind), n + 1, set()
                if got:
                    seen = set(got)
                    o["said"].append(got)
                    while m < end and len(seen) == 1 and "" not in seen and s == whole and re.match(r"\W*(?:the )?(?:right eye|left eye|od|os)\b", spans[m], I):     # "... OD superior defect. OS full."
                        more = _place(spans[m], kind, header=True) if _known(_bare(spans[m], kind), kind) and _finds(spans[m], kind) and not STRUCTURE.search(spans[m]) else None
                        if not more or "" in more or set(more) & seen:
                            break
                        o["said"].append(more); used.add(m); seen |= set(more); m += 1
                    if _upset(spans, m, on[kind]) or last_back >= m:
                        o["unclear"] = True
                    if last_back >= m and any(k in back and (sr.SIDE.search(spans[k]) or SPECIFIC[kind].search(spans[k]) or SCAN_WORD.search(spans[k])) for k in range(m, len(spans))):
                        o["said"] = []
                    continue
        for k in named:                                                                       # it names the scan, and was not understood
            out[k]["unclear"] = True
            if _offerable(whole) and _finds(whole, k) and not (last_back > n and any(sr.SIDE.search(spans[b]) or SPECIFIC[k].search(spans[b]) for b in back if b > n)):
                out[k]["maybe"].append(whole)
    return out


def _upset(spans: list[str], m: int, last: int) -> bool:
    """Do the sentences after a statement go on about the scan in words that were not placed? ("There is also a small cyst.")"""
    return last >= m or m < len(spans) and bool(GOES_ON.match(spans[m]))


# The exam finding that shows what the scan shows. visual_field: the exam holds the confrontation test, which is another test: never offered as
# the read of a formal field, only watched (a correction there means the dictated words may be wrong too).
PARTS = {"oct_macula": ["macula"], "oct_nerve": ["optic_nerve"], "visual_field": ["visual_fields"], "fundus_photo": ["optic_nerve", "macula", "vessels", "periphery"], "outside_report": []}
WORDS = {"macula": "Macula", "optic_nerve": "Optic nerve", "vessels": "Vessels", "periphery": "Periphery", "visual_fields": "Visual fields"}


def _exam(kind: str, eye: str, now: dict, draft: dict) -> list[dict]:
    """The note's findings for the part this scan shows. `held`: not offered before the physician has changed it, because the review still asks
    about its eye or its words."""
    drafted, out = draft.get("findings") or {}, []
    flagged = {i.get("field") for i in draft.get("review") or [] if i.get("kind") != "missing"}
    for part in PARTS.get(kind, []):
        for e in ("od", "os") if eye == "OU" else (eye.lower(),) if eye in ("OD", "OS") else ():
            f = f"{part}_{e}"
            quotes = " ".join(q.get("quote") or "" for q in draft.get("evidence") or [] if q.get("field") == f)
            wrong_eye = sr.sides(quotes) and e.upper() not in sr.sides(quotes)
            out.append({"field": f, "label": WORDS[part] + ({"od": " right eye", "os": " left eye"}[e] if eye == "OU" else ""),
                        "text": (now or {}).get(f) or None, "drafted": drafted.get(f) or None, "held": f in flagged or bool(wrong_eye) or part == "visual_fields"})
    return out


def offers(studies: list[dict], transcript: str, now: dict, draft: dict, mine: bool = True) -> list[dict]:
    """For each scan of the visit: {study_id, said: [words], maybe: [words], exam: [...], pick: 'said' | 'exam' | None}."""
    kinds = {s["kind"] for s in studies} & set(FINDINGS)
    heard = dictated(transcript, kinds)
    out = []
    for s in studies:
        eye, kind = s["eye"], s["kind"]
        h = heard.get(kind) or {"said": [], "maybe": [], "done": set(), "unclear": True}
        said, maybe = [], []
        for got in h["said"]:
            if eye == "OU" and ("" in got or set(got) == {"OD", "OS"}):
                said.append(_trim(got.get("") or (got["OD"] if got["OD"] == got["OS"] else f"{_trim(got['OD'])}. {_trim(got['OS'])}")))
            elif eye in got:
                said.append(_trim(got[eye]))
            elif "" in got or eye not in ("OD", "OS"):
                maybe += [_trim(x) for x in got.values()]
        for w in h["maybe"]:
            if eye not in ("OD", "OS") or not sr.sides(w) or eye in sr.sides(w):
                maybe.append(_trim(w))
        said, maybe = list(dict.fromkeys(said)), list(dict.fromkeys(maybe))
        exam = _exam(kind, eye, now, draft)
        alone = sum(o["kind"] == kind and (o["eye"] == eye or "OU" in (o["eye"], eye)) for o in studies) == 1
        pick = None
        if mine and alone and eye in ("OD", "OS", "OU") and not h["unclear"] and not maybe:
            if len(said) == 1:
                pick = "said"
            elif not h["said"] and kind == "oct_macula" and (h["done"] & {eye, "OU", ""} or eye == "OU" and h["done"]) and exam and all(x["text"] and _known(_bare(x["text"], kind), kind) and _finds(x["text"], kind) and (not x["held"] or x["text"] != x["drafted"]) for x in exam):
                pick = "exam"                                # "OCT macula done today": what was described of the macula is what the scan was read for
        out.append({"study_id": s["study_id"], "said": said, "maybe": maybe, "exam": exam, "pick": pick})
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
    audit.read(conn, "imaging_studies", studies, "study_id")
    by = {n["kind"]: n for n in notes if not (n["content"] or {}).get("redacted")}  # words of a recording the patient took back are never offered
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
    return {"encounter_id": encounter_id, "mine": str(e["provider_id"]) == user["sub"], "patient_id": e["patient_id"], "status": e["status"], "date_of_service": e["date_of_service"], "draft_version": draft and draft["version"],
            "treated": sorted(treated), "studies": [{**o, "kind": s["kind"], "eye": s["eye"]} for s, o in zip(studies, said) if s["read_revision"] is None]}
