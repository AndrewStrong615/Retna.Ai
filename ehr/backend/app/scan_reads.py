"""What the physician said about today's scans, offered as the read (cycle 1, weak point 2).

A dictated "OCT macula left eye trace subretinal fluid" used to come back as an unread scan that had to be opened and typed about again. This
module finds the words; the physician looks at the scan beside the last one and presses once. Nothing here saves a read.

Words may STAND in the box of a scan (`pick`) only when the whole dictation about that kind of scan was understood:
- a sentence names the test, in which every single word is known (VOCABULARY below), with the eye in a plain place. One word that
  is not known ("baseline", "her twin", "the treated eye", "except") and the sentence is only a button.
- and every sentence after it, up to the assessment, is surely about something else (`_other_topic`: "Lens clear", "Inject Eylea OS") or is
  itself an understood statement about a scan. "Left eye slightly worse", "Poor signal", "My bad, left eye" are none of these.
- and what was said just before does not make it an old scan, an order or somebody else's (`_setting`).
Everything else that may be about the scan is a button that shows the words (`maybe`); words of an order, an earlier scan, another person, or
a sentence that was corrected are not offered at all. When a wording is missing, add WORDS to the vocabulary; never relax "every word is known":
the first version refused known-bad words instead, and a reviewer filled 237 of 479 boxes wrongly (tests/test_scan_reads.py keeps the worst).
An unknown wording costs the physician one press. Words about the wrong eye would cost more."""
from __future__ import annotations

import re
from uuid import UUID

from fastapi import Depends, HTTPException

from . import audit, auth, coverage, scribe_review as sr, treatments
from .main import app, conn_for
from .textcheck import trim

I = re.I
_set = lambda s: frozenset(s.split())

# ---------- the known words ----------
LINK = _set("it done or but / the a an of in on at to is are and with shows show showing demonstrates reveals has there both also okay ok so now looking reviewed confirms confirming her his today today's this visit scan scans")
AMOUNT = _set("no not without trace small tiny large mild moderate severe minimal slight slightly few some more less only very mostly mildly markedly significant significantly definite new residual "
              "persistent recurrent chronic good early advanced evidence any superior inferior nasal temporal superiorly inferiorly nasally temporally superotemporal inferotemporal superonasal inferonasal "
              "central centrally peripheral remains still continued continues looks appears completely nearly almost average quality signal two three four gone pocket pockets amount degree shallow focal subtle much diffuse dense scattered intermediate involving minus")
RESULT = _set("wnl unremarkable normal abnormal stable unchanged change changes improved improving improvement better worse worsened worsening progressed increased increasing decreased decreasing reduced resolved resolving negative limits")
FINDINGS = {
    "oct_macula": _set("dry wet flat fluid srf irf edema oedema cystoid cystic cyst cysts drusen erm membrane traction vma vmt vitreomacular adhesion hole holes pseudohole lamellar ped detachment atrophy atrophic "
                       "thick thickened thickening thin thinned thinning microns exudate exudates exudation cnv shrm schisis scar disruption cme dme wrinkling closed intact attached microaneurysms neovascularization loss"),
    "oct_nerve": _set("thin thinned thinner thinning thick thickened thickening borderline swelling swollen edema microns progression loss defect defects full intact"),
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
FIELD_TODAY = re.compile(r"\bvisual field(?: test)?,? (?:today|shows|done|od|os|ou|(?:right|left|both) eyes?)\b|\bvisual fields show\b", I)
FIELD = re.compile(FORMAL_FIELD.pattern + r"|\bvisual fields?\b", I)
FUNDUS_PHOTO = re.compile(r"\b(?:(?:color )?(?:fundus|disc|optos|retinal) (?:photos?|photographs?|photography)|optos)\b", I)
PHOTO = re.compile(r"\b(?:photos?|photographs?|photography|optos)\b", I)
NAMES = {"oct_macula": re.compile(r"\boct(?: scans?)?(?: of the| of| the)? (?:maculae?|macular|mac)\b|\b(?:macular?|mac) oct\b|\boct\b|\boptical coherence tomography\b", I),
         "oct_nerve": re.compile(r"\boct(?: scans?)?(?: of the| of| the)? (?:optic )?(?:nerves?|discs?|rnfl)\b|\b(?:optic )?(?:nerve|disc|rnfl) oct\b|\boct\b|\brnfl\b", I),
         "visual_field": FIELD, "fundus_photo": FUNDUS_PHOTO}

# ---------- eyes ----------
# An eye that is surely an eye. A bare "right" or "left" ("a little fluid left", "right at the fovea") only counts beside its opposite.
_PART = r"(?:eyes?|macula\w*|optic|nerves?|discs?|foveas?|retinas?)"
STRONG = re.compile(rf"\b(?P<od>od)\b|\b(?P<os>os)\b|\b(?P<ou>ou|both eyes|either eye|both (?=(?:macula\w*|nerves?|discs?|optic|fields?)\b)|bilateral(?:ly)?|each eye)\b"
                    rf"|\b(?P<side>right|left)(?: eyes?\b| (?={_PART}\b))|\b(?<=\bthe )(?P<side2>right|left)(?=\s*(?:$|[,;:.)])| (?:is|shows|has|with|looks|and|but|today|still|remains)\b)", I)
OTHER_EYE = re.compile(r"\b(?:other|fellow|contralateral|same|opposite|that|one|treated|injected|good|bad|better|worse|first|second|operated) (?:eye|side)\b|\bvice versa\b|\b(?:re|le|[rl] eye|o(?:\.\s?|\s)[ds])\b", I)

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
TAKEN_BACK = re.compile(sr.CORRECTION.pattern + r"|\b(?:other way|revers(?:e|ed) (?:that|those|the)|swap\w*|flip(?:ped)?|backwards|(?:scratch|strike|cancel|forget|delete|ignore|disregard|change|check|take) that|disregard|never ?mind|undo that|remove that|take out the|start over|redo|my bad|pardon|apolog\w+|whoops|nope|error,|(?:switch|swap|replace|move|put) (?:the eyes|that|this|those|them|right|left)|belongs? to|appl(?:y|ies) to|mislabel\w*|addendum|restate|eyes are|(?:switch|swap) (?:od|os|right|left)|should have been|revers\w+|incorrect|confused|should read|not (?:her|his) \w+|different chart|under the (?:left|right)|mix(?:ed)? (?:up|them)|"
                        r"mis(?:spoke|read|said|take\w*)|oops|excuse me|hold on|wrong|i (?:said|meant)|i should say|edit|correction|corrected|typo|i had the|i disagree|should be (?:the )?(?:left|right|od|os)|(?:that|this|it)(?: i|'?)s (?:the )?(?:left|right|od|os)|"
                        r"that was|not (?:the )?(?:left|right|od|os)|closer look|second look|(?:left|right) eye that is)\b|^\W*(?:please )?(?:change|amend|add|replace)\b|^\W*no\b(?:\W*$|[.,]? (?:the )?(?:left|right|od|os)\b)", I)
JUST_AN_EYE = re.compile(r"^\W*(?:(?:yes|yeah|no|the|on|in|of|for|oh|uh|um|okay|well|make|it|its|it's|that|that's|this|say|is|was|be|should|all|just|only|both|rather|mean|sorry|and|also|same)\W+)*(?:right|left|od|os|ou|both)(?: eyes?| side)?\W*$", I)
STRUCTURE = re.compile(r"\b(?:lids?|cornea\w*|conj\w*|chamber|iris|lens|cataracts?|vitre\w*|macula\w*|retina|nerves?|discs?|vessels?|periphery|pupils?|vision|acuity|pressures?|iop|exam)\b", I)
GOES_ON = re.compile(r"^\W*(?:that|this|these|those|it|its|it's|there|there's|but|except|however|though|although|also|still|now|on (?:the|closer)|images?)\b", I)
SPECIFIC = {"oct_macula": re.compile(r"\b(?:fluid|srf|irf|o?edema|cyst\w*|erm|traction|vmt|ped|cnv|schisis|exudat\w*|detachment|dry|wet|hole)\b", I),
            "oct_nerve": re.compile(r"\b(?:thin\w*|rnfl|swelling|borderline)\b", I),
            "visual_field": re.compile(r"\b(?:arcuate|step|scotomas?|defects?|depression|constrict\w*|full)\b", I),
            "fundus_photo": re.compile(r"\b(?:h[ae]*morrhages?|nevus|exudates?|microaneurysms?)\b", I)}
HARD = {"oct_macula": re.compile(r"\b(?:fluid|srf|irf|subretinal|intraretinal|cyst\w*|traction|erm|cnv|cme|dme|pockets?|macular? (?:o?edema|swelling))\b", I),
        "oct_nerve": re.compile(r"\b(?:rnfl|thin\w*|swelling)\b", I), "visual_field": re.compile(r"\b(?:arcuate|step|scotomas?|defects?|depress\w+|constrict\w*|loss)\b", I),
        "fundus_photo": re.compile(r"\b(?:h[ae]*morrhages?|nevus|exudates?|microaneurysms?|drusen)\b", I)}
DIAGNOSIS = re.compile(r"\b(?:amd|armd|macular degeneration|dme|cme|macular? o?edema|\w*retinopathy|n?pdr|glaucoma\w*|suspect|ocular hypertension|epiretinal membrane|erm|macular hole|central serous|csc|csr|occlusion|[bc]rvo|diabet\w*|uveitis|detachment|nevus)\b", I)
SCAN_WORD = re.compile(r"\b(?:scans?|images?|imaging|photos?|oct|signal|artifacts?|it|read|above)\b", I)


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


DATE = re.compile(r"\b(?:19|20)\d\d\b|\b\d+[./-]\d+[./-]\d+\b|\b\d+[/-]\d+\b|\b\d+ \d+\b")


def _known(text: str, kind: str, words=None) -> bool:
    """Is every word of it (test name, eyes and comparisons aside) known? One that is not, or a date, and nothing is filled in."""
    voc = (words or VOCABULARY[kind]) | (_set("showed was were had did") if words is None and re.search(r"\btoday\b", text, I) else frozenset())
    return not DATE.search(text) and all(w in voc or w[0].isdigit() and words is None for w in _words(text))


def _bare(text: str, kind: str) -> str:
    """The text without the name of the test, the eyes and the comparisons."""
    t = NAMES[kind].sub(" ", _compared(text))
    return re.sub(r"\b(?:right|left)\b", " ", STRONG.sub(" ", t), flags=I)


def _finds(text: str, kind: str) -> bool:
    """Does it state a result (not only a place, an amount or a time)?"""
    t = _bare(text, kind)
    return any(w in FINDINGS[kind] or w in RESULT for w in _words(t)) or bool(re.search(r"\b(?:thickness|subfield|cst|average)\b\D{0,12}\d{2,3}\b|\bmd\b\D{0,8}\d", t, I))


NEGATION = re.compile(r"\b(?:no|not|without|negative|resol\w+|less|any)\b", I)
WHERE = _set("superior inferior nasal temporal superiorly inferiorly nasally temporally superotemporal inferotemporal superonasal inferonasal central centrally peripheral gone")


def _whole(piece: str, kind: str) -> bool:
    """Does a piece of a sentence stand by itself? Not when it ends in the "no" or "trace" of the next one ("right eye dry and no | left eye fluid")."""
    w = _words(re.sub(r"\W*(?:\band\W*)?(?:\bthe\W*)?$", "", _bare(piece, kind), flags=I))
    return bool(w) and w[-1] not in (AMOUNT | LINK) - WHERE


def _place(s: str, kind: str, header: bool = False) -> dict[str, str] | None:
    """{eye: the words about it}, for a sentence of known words only. {"": s} = no eye was named. None = cannot be placed."""
    eyes = _eyes(s, bare=True)
    if eyes is None:
        return None
    name = NAMES[kind].search(s)
    if len(eyes) == 3 and eyes[0][0] == "OU" and not _finds(s[:eyes[1][1]], kind):            # "OCT macula OU: OD dry, OS trace fluid"
        eyes = eyes[1:]
    named = [e for e, _, _ in eyes]
    if not named:
        return {"": s}
    if len(named) == 1:
        if _eyes(s) is None:                                           # one bare "left": an eye, or what is left?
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
    if not _finds(s[:a1], kind) and _finds(s[z2:], kind) and _finds(s[a1:a2], kind):          # "right eye dry, left eye fluid"
        if any(w not in LINK for w in _words(_bare(s[:a1], kind))):                            # "no right eye fluid, left eye dry": the "no" belongs to the right eye
            return None
        one, two = s[a1:a2], s[a2:]
        gap = re.sub(r"\bthe\s*$", "", one, flags=I)
        joined = re.search(r"(?:[,;:.]|\b(?:and|but|while|whereas))\s*$", gap, I)
        if not joined and (re.search(r"[,;]", gap) or _eyes(s) is None) or not _whole(one, kind):
            return None
        if not re.search(r"[,;:.]", gap[-3:]) and re.search(r"\b(?:and|but)\s+(?:(?!and\b|but\b|the\b|in\b|on\b)\w+\s+){1,2}$", one, I):      # "right eye dry and worsening left eye edema"
            return None
        same = [sorted(w for w in _words(_bare(x, kind)) if w in FINDINGS[kind]) for x in (one, two)]
        if same[0] == same[1] and len(sr.clauses(two)) > 1 and len(sr.clauses(one)) == 1:      # "right eye fluid, left eye fluid, improved": which of them, or both?
            return None
        return {e1: one, e2: two}
    parts = sr.clauses(s)                                                                      # "dry in the right eye and fluid in the left eye"
    if len(parts) != 2 or not (a1 < parts[1][0] <= a2) or not _finds(s[:a1], kind) or not _finds(s[parts[1][0]:a2], kind):      # "edema OD and OS resolved": both resolved?
        return None
    one, two = s[:parts[0][1]], s[parts[1][0]:]
    if NEGATION.search(one) and re.search(r"\b(?:and|or)\b", s[parts[0][1]:parts[1][0]] + two[:4], I) and not NEGATION.search(two):
        return None                                                                            # "no fluid right and edema left": is the edema denied too?
    return {e1: one, e2: two}


TREAT = "|".join(rx.pattern for rx, _ in treatments.DRUGS) + r"|\b(?:inject\w*|drops?|vitamins?|areds|amsler|laser|glasses|dilat\w*|refer\w*|surgery)\b"
TREATMENT = re.compile(TREAT, I)
TAIL = _set("and so then we i will we'll i'll let's please to order repeat return rtc follow followup up recheck re check schedule get obtain see her him them you back again in continue observe monitor watch inject treat extend start "
            "the a an at for on with it oct hvf scan field fields photo photos test exam visit next same drops treatment treatments injection injections current plan interval week weeks month months year years day days one two three "
            "four five six seven eight nine ten twelve today tomorrow now both eyes eye right left od os ou macula nerve visual consider every other")


def _tail(s: str, kind: str) -> str:
    """The sentence without a plan at its end ("stable today, repeat in four months"). Only a tail that is a plan in every word is cut:
    "repeat was normal" and "consider artifact" are results."""
    for a, _ in sr.clauses(s)[1:]:
        rest = s[a:]
        if PLANNED.match(rest):
            eyes, own = _eyes(rest), _eyes(s[:a])
            other = eyes is None or own is None or {e for e, _, _ in eyes} - {"OU"} - {e for e, _, _ in own}
            known = all(w in TAIL or w[0].isdigit() for w in _words(TREATMENT.sub(" ", rest)))
            return s if other or not known or re.search(r"\b(?:but|except|however|though|while|whereas)\b\W*$", s[:a], I) else s[:a]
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


def _plain(s: str, whole: str, kind: str) -> bool:
    """Is the test named so that it can only be today's test on the machine?"""
    if not NAMES[kind].search(s) or NOT_DONE.search(s) or OTHER_EYE.search(s) or s.endswith("?") or re.search(r"\bor\b", s, I) and not NEGATION.search(s) or re.search(r"(?<!without )(?<!no )\bany\b|\bis there\b", s, I):
        return False
    if kind == "visual_field":
        return bool(FORMAL_FIELD.search(s) or FIELD_TODAY.search(s) and re.search(r"\b(?:arcuate|step|scotomas?|depress\w+|constrict\w*)\b", s, I))      # "visual field right eye full" may be the test at the chair
    return not ("oct" in _names(whole) and OTHER_OCT[kind].search(s))


# A bare "OCT shows superior thinning" is of the nerve, though only a macula scan is on file
OTHER_OCT = {"oct_macula": re.compile(r"\b(?:superior\w*|inferior\w*|quadrants?|borderline|thin\w*)\b", I), "oct_nerve": re.compile(r"\b(?:nasal\w*|temporal\w*|central\w*|edema)\b", I), "fundus_photo": re.compile("(?!)")}


def _said(t: str, kind: str, header: bool = False) -> dict[str, str] | None:
    """The placed words of a sentence that is a result of this scan in every word; None when it is not."""
    b = _bare(t, kind)
    return _place(t, kind, header) if _finds(t, kind) and _known(t if DATE.search(b) else b + (" today" if re.search(r"\btoday\b", t, I) else ""), kind) and not _names(b) - {kind} - ({"visual_field"} if kind == "visual_field" else set()) else None


STRUCTURES = {"front": r"lids?|lash\w*|conjunctiva|cornea\w*|(?:anterior )?chambers?|iris|lens|cataracts?|pciol|iol|pupils?|apd|motility|vision|acuity|refraction|pressures?|iop|angles?|gonio\w*|vitreous",
              "macula": r"maculae?|fovea", "nerve": r"optic nerves?|nerves?|discs?|cups?", "back": r"vessels?|periphery|peripheral retina"}
OWN = {"oct_macula": ["macula"], "oct_nerve": ["nerve"], "visual_field": [], "fundus_photo": ["macula", "nerve", "back"]}
ELSEWHERE = {k: re.compile(r"\b(?:" + "|".join(v for x, v in STRUCTURES.items() if x not in own) + r")\b", I) for k, own in OWN.items()}
ITS_OWN = {k: re.compile(r"\b(?:" + "|".join([*(STRUCTURES[x] for x in own), "retina", "retinal"]) + r")\b", I) for k, own in OWN.items()}


# how a visit ends: "Six weeks.", "She agrees.", "Risks reviewed."
CLOSING = re.compile(r"^\W*(?:(?:return|back|see (?:you|her|him|them)|rtc|in|about|another|again|and|one|two|three|four|five|six|seven|eight|nine|ten|twelve|a|\d+|to|-) *)*(?:days?|weeks?|months?|years?)\W*$"
                     r"|^\W*(?:(?:he|she|they|patient|we|i|all|the|her|his|their|risks?|benefits?|alternatives?|consent|questions?|options?|discussed|reviewed|explained|answered|agrees?|understands?|understood|signed|obtained|happy|comfortable|"
                     r"wishes|wants|to|proceed|and|with|is|are|were|was|plan|thank you|thanks|call|us|if|problems?|worse|sooner|or|new|symptoms?|precautions?|given|as|needed)\W+)+$", I)


def _other_topic(t: str, kind: str) -> bool:
    """Is this sentence surely about something else than this scan? Named by what it IS about, never by what it lacks: "Hard to be sure." and
    "Slightly worse on the left." name nothing, so they may be about the scan."""
    if TAKEN_BACK.search(t) or JUST_AN_EYE.match(t) or GOES_ON.match(t) or OTHER_EYE.search(t) or DOUBT.search(t):
        return False
    named = _names(t)
    result = any(w in FINDINGS[kind] or w in RESULT for w in _words(t))
    if CLOSING.match(t):
        return True
    if HARD[kind].search(t) and not (named and not named & {kind, "oct"}):
        return False
    if PLANNED.match(t) or TREATMENT.search(t):                       # a plan or a treatment, as long as it states no result
        return not result and not (SCAN_WORD.search(t) and (not PLANNED.match(t) or re.search(r"\btoday\b", t, I)))
    if named:
        return not named & {kind, "oct"}
    return bool(ELSEWHERE[kind].search(t)) and not ITS_OWN[kind].search(t) and not SCAN_WORD.search(t)


DOUBT = re.compile(r"\b(?:before|after|since) the\b|\bat that time\b|\b(?:probabl\w*|maybe|perhaps|likely|possib\w*|limit\w*|view|taped|tests?|artifacts?|due|because|from the|\w*reliable|hard|partial\w*|poor|pending|later|then|at the er|here|at onset|initially|post-?treatment|(?:that|another|left|right) one|one again|moved|leak\w*|spot|notch|degrad\w*|blocks?|opacity|during|ptosis|as well)\b", I)
INTERVAL = re.compile(r"\blast (?:\w+ ){0,5}?(?:\w+ (?:days?|weeks?|months?|years?) ago)|\b20/\d+", I)
NOT_TODAY = re.compile(EARLIER.pattern + r"|\b(?:order(?:s|ed)?|please|next|outside|optometrist|referr\w*|saw|seen by|present\w*|original\w*|initially|found|first|transferr?\w*|(?:pre|post)-?treatment|started|technician|procedures?|codes?|seen|sent|onset|emergency|er|note|report|dr|diagnosed|at diagnosis|then|testing|scans to|billing|chart|example|when|want|tests|mother|mom|father|dad|sister|brother|son|daughter|wife|husband|twin|friend)\b", I)


def _setting(spans: list[str], n: int, heard) -> bool:
    """Do the sentences before put this one into the past, on an order list, or on another person? ("Records from Dr. Smith reviewed. OCT ...")
    Looked at back to the last sentence of today's exam. "today" in the sentence itself settles it."""
    if re.search(r"\btoday\b", spans[n], I):
        return False
    for m in reversed(range(n)):
        t = INTERVAL.sub(" ", _compared(spans[m]) if m in heard else spans[m])          # "less than last time" is said of today, but only in a sentence understood as a result: "no scan since last visit" is not
        if NOT_TODAY.search(t) or PLANNED.match(t) or DATE.search(t):
            return True
        if STRUCTURE.search(t) or _names(t):
            return False
    return False


def dictated(transcript: str, kinds: set[str]) -> dict[str, dict]:
    """For each kind of scan on file: {said: [{eye: words}], maybe: [sentence], unclear: bool}."""
    text = re.sub(r"\bo\.\s?([ds])\.(?=\s*([a-z,;:])?)", lambda m: "O" + m[1].upper() + ("" if m[2] else "."), coverage.physician_words(transcript or ""), flags=re.A)
    spans = [text[a:b].strip() for a, b in sr.sentences(text)]
    out = {k: {"said": [], "maybe": [], "unclear": False} for k in kinds}
    if not kinds or not any(_names(t) for t in spans):
        return out
    if any(len(t) > 1500 for t in spans):                               # nobody speaks such a sentence: speech to text went wrong
        return {k: {**v, "unclear": True} for k, v in out.items()}
    end = next((n for n, t in enumerate(spans) if CONCLUSION.match(t)), len(spans))          # from here on: assessment and plan
    plan = next((n for n, t in enumerate(spans) if PLAN_LABEL.match(t)), len(spans))
    back = [n for n, t in enumerate(spans) if TAKEN_BACK.search(t) or JUST_AN_EYE.match(t)]
    octs = {k for k in kinds if k.startswith("oct_")}
    heard: dict[int, str] = {}                                          # sentence -> the kind of scan it is an understood statement about
    first: dict[str, int] = {}
    for n, whole in enumerate(spans):
        said_of = _names(whole)
        named = (said_of - {"oct"} | (octs if len(octs) == 1 else {"oct_macula", "oct_nerve"}) if "oct" in said_of else said_of) & kinds
        if n in heard or not named or n >= plan or PLANNED.match(whole) and not re.search(r"\btoday\b|\bshow", whole, I):       # an order for later says nothing about today's scan
            continue
        if TAKEN_BACK.search(whole) or n + 1 in back:                                         # corrected at once: not offered at all
            for k in named:
                out[k]["unclear"] = True
            continue
        kind = next(iter(named)) if len(said_of) == 1 and len(named) == 1 else None
        s = _tail(whole, kind) if kind else whole
        if kind and _plain(s, whole, kind):
            o, eyes = out[kind], _eyes(s)
            done = eyes is not None and _known(re.sub(r"\bright\b|\bleft\b", " ", STRONG.sub(" ", NAMES[kind].sub(" ", s)), flags=I), kind, DONE)      # "OCT macula done today both eyes"
            got = None if done else _said(s, kind)
            if done or got:
                heard[n] = kind
                first.setdefault(kind, n)
                o["unclear"] |= _setting(spans, n, heard) or n > end and not re.search(r"\bshow", whole, I)      # under the assessment "OCT macula OS, edema" is an order with its reason
                if not done:
                    o["said"].append(got)
                taken = {"OD", "OS"} if not eyes or "OU" in {e for e, _, _ in eyes} else {e for e, _, _ in eyes}
                seen, m = set(got or ()), n + 1                                               # and then "Right eye dry. Left eye trace fluid."
                while m < end and (done or len(seen) == 1 and "" not in seen and s == whole) and not _names(spans[m]) and not STRUCTURE.search(re.sub(r"\bretinal\b", "", spans[m])) and not TAKEN_BACK.search(spans[m]):
                    more = _said(spans[m], kind, header=True)
                    if not more or "" in more or set(more) & seen or done and not set(more) <= taken or "oct" in said_of and OTHER_OCT[kind].search(spans[m]):
                        break                                                                 # also "OCT macula OD today. Left eye dry."
                    o["said"].append(more)
                    heard[m] = kind
                    seen |= set(more)
                    m += 1
                continue
        for k in named:                                                                       # it names the scan, and was not understood
            out[k]["unclear"] = True
            if _offerable(whole) and _finds(whole, k):
                out[k]["maybe"].append(whole)
    late = any(re.search(r"\b(?:scans?|images?|imaging)\b", t, I) and not PLANNED.match(t) for t in spans[end:])     # "Assessment: edema seen on today's scan"
    for k, n in first.items():
        o = out[k]
        loose = [t for m, t in enumerate(spans[n + 1:end], n + 1) if heard.get(m) is None and not _other_topic(t, k)]
        added = any(m > n and SPECIFIC[k].search(t) and not CONCLUSION.match(t) and not DIAGNOSIS.search(t) and m not in heard for m, t in enumerate(spans[end:], end))      # "Add trace fluid on the left."
        o["unclear"] |= bool(loose) or added or late or any(b > n for b in back)
        o["maybe"] += [t for t in loose[:2] if _finds(t, k) and _offerable(t) and not _names(t) and not STRUCTURE.search(t)]
        if any(b > n and (sr.SIDE.search(spans[b]) or SPECIFIC[k].search(spans[b]) or SCAN_WORD.search(spans[b])) for b in back):
            o["said"], o["maybe"] = [], []
    for k in kinds - set(first):
        if any(sr.SIDE.search(spans[b]) or SPECIFIC[k].search(spans[b]) for b in back if any(spans.index(t) < b for t in out[k]["maybe"])):
            out[k]["maybe"] = []
    return out


# The exam finding that shows what the scan shows. visual_field: the exam holds the confrontation test, which is another test: never offered as
# the read of a formal field, only watched (a correction there means the dictated words may be wrong too).
PARTS = {"oct_macula": ["macula"], "oct_nerve": ["optic_nerve"], "visual_field": ["visual_fields"], "fundus_photo": ["optic_nerve", "macula", "vessels", "periphery"], "outside_report": []}
WORDS = {"macula": "Macula", "optic_nerve": "Optic nerve", "vessels": "Vessels", "periphery": "Periphery", "visual_fields": "Visual fields"}


# Any word about a test, a machine or a number only a machine gives: "both scans look worse", "thickness 412", "Spectralis shows new cysts"
ANY_TEST = re.compile(r"\b(?:scans?|scanned|images?|imaged|imaging|pictures?|tests?|testing|studies|diagnostics?|print-?outs?|machines?|tomogra\w*|(?:sd|oct)-?octa?|octa?s|octa|oct-a|o\. ?c\. ?t\b|o c t\b|b-?scans?|hvfs?"
                      r"|photos|photographs?|autofluor\w*|faf|optos|optomap|spectralis|cirrus|heidelberg|topcon|zeiss|hrt|thickness|microns?|cst|cmt|subfield|rnfl|nfl|nerve fib\w+|gcc|gcl|gc-?ipl|ganglion|segmentation|signal|irf|srf|shrm)\b", I)
# "OCT macula done today, both eyes": the test was taken, and nothing is said about what it shows. Every word must be one of these.
ONLY_TAKEN = re.compile(r"\W*(?:(?:the|an?|of|and|also|we|i|in|on|for|was|were|is|are|both|each|right|left|eyes?|od|os|ou|today|done|taken|performed|obtained|completed|did|got"
                        r"|octs?|macula\w*|optic|nerves?|discs?|rnfl|fundus|photos?|photographs?|visual|fields?|humphrey|hvfs?|scans?|images?|imaging|tests?|testing|2?[134]0?-2)\b\W*)+", I)


def _mentioned(transcript: str) -> set[str]:
    """Every kind of scan anyone says something about, except that it was taken or, in plan words only, that it is to be done later. A word for tests in
    general stands for every kind. Whoever speaks: a wrong speaker label must not hide a result."""
    out = set()
    for a, b in sr.sentences(transcript or ""):
        t = transcript[a:b]
        if ONLY_TAKEN.fullmatch(t) or PLANNED.match(t) and all(w in TAIL or w[0].isdigit() for w in _words(t)):
            continue
        names = _names(t)
        out |= set(FINDINGS) if ANY_TEST.search(t) else names | ({"oct_macula", "oct_nerve"} if "oct" in names else set())
    return out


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
    """For each scan of the visit: {study_id, said: [words], maybe: [words], exam: [...], pick: 'said' | None, silent}."""
    kinds = {s["kind"] for s in studies} & set(FINDINGS)
    heard, named = dictated(transcript, kinds), _mentioned(transcript)
    out = []
    for s in studies:
        eye, kind = s["eye"], s["kind"]
        h = heard.get(kind) or {"said": [], "maybe": [], "unclear": True}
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
        pick = "said" if mine and alone and eye in ("OD", "OS", "OU") and not h["unclear"] and not maybe and len(said) == 1 else None
        # nothing at all is said about this kind of scan: its one exam finding may then join the signing window's button "Use my exam findings" (never filled in by itself)
        silent = mine and alone and kind not in named and not (h["said"] or h["maybe"] or h["unclear"])
        out.append({"study_id": s["study_id"], "said": said, "maybe": maybe, "exam": exam, "pick": pick, "silent": silent})
    return out


def _visit(conn, e, user) -> dict:
    """Everything the visit's note says about its scans right now: the offers per scan, computed anew each time it is asked."""
    encounter_id = e["encounter_id"]
    studies = conn.execute("SELECT s.study_id, s.kind, s.eye, s.read_revision FROM imaging_studies s WHERE s.encounter_id = %s AND EXISTS (SELECT 1 FROM imaging_instances i "
                           "WHERE i.study_id = s.study_id AND i.status = 'stored') ORDER BY s.created_at", (encounter_id,)).fetchall() if e["status"] != "cancelled" else []
    notes = conn.execute("SELECT DISTINCT ON (kind) note_id, version, kind, transcript, content FROM notes WHERE encounter_id = %s ORDER BY kind, version DESC", (encounter_id,)).fetchall()
    audit.read(conn, "notes", notes, "note_id")
    audit.read(conn, "imaging_studies", studies, "study_id")
    by = {n["kind"]: n for n in notes if not (n["content"] or {}).get("redacted")}  # words of a recording the patient took back are never offered
    draft = by.get("ai_draft")
    # the draft came from a conversation that may be about another patient: none of its words
    if draft and conn.execute("SELECT 1 FROM ambient_finalizations f JOIN ambient_identity_holds h USING (session_id) WHERE f.encounter_id = %s AND f.note_version = %s AND "
                              "h.status <> 'resolved' LIMIT 1", (encounter_id, draft["version"])).fetchone():
        draft = {**draft, "transcript": "", "content": {}}
        by.pop("signed", None)
    now: dict = {}
    if draft:
        now = draft["content"].get("findings") or {}
        working = conn.execute("SELECT draft_id, content FROM physician_drafts WHERE encounter_id = %s AND source_draft_version = %s ORDER BY revision DESC LIMIT 1",
                               (encounter_id, draft["version"])).fetchone() if draft["content"] and e["status"] not in ("signed", "billed") else None
        if working:
            now = audit.read(conn, "physician_drafts", [working], "draft_id")[0]["content"].get("findings") or now
        elif by.get("signed"):
            now = by["signed"]["content"].get("findings") or now
    mine = str(e["provider_id"]) == user["sub"] and "amendment" not in by          # an amendment may say that the words were wrong
    said = offers(studies, (draft or {}).get("transcript") or "", now, (draft or {}).get("content") or {}, mine)
    code = ((by.get("signed") or draft or {}).get("content") or {}).get("billing") or {}
    treated = {eye for p in code.get("procedures") or [] for m in p.get("modifiers") or [] for eye in {"RT": ["OD"], "LT": ["OS"], "50": ["OD", "OS"]}.get(m, [])}
    return {"transcript": (draft or {}).get("transcript") or "", "note": max((n["version"] for n in notes if n["kind"] in ("ai_draft", "amendment")), default=0), "treated": sorted(treated),
            "studies": [{**o, "kind": s["kind"], "eye": s["eye"], "read": s["read_revision"] is not None} for s, o in zip(studies, said)]}


ENCOUNTER = "SELECT encounter_id, patient_id, provider_id, status, date_of_service FROM encounters WHERE encounter_id = "


def still_said(conn, user, study_id, text: str, by_itself: bool, note: int, exam: list) -> bool:
    """Dictated words are only recorded while the note still offers them for this scan: another window may have made it again or corrected a
    finding since. note, exam = the note and the exam findings of this scan that were on the screen when the words were chosen: any other now, and they
    have to be chosen again. by_itself = they stood in the box without a press, which also needs an exam finding nobody changed. The visit is locked first (the
    order of process, save and sign), so nothing changes between this answer and the read."""
    e = conn.execute(ENCOUNTER + "(SELECT encounter_id FROM imaging_studies WHERE study_id = %s) FOR SHARE", (study_id,)).fetchone()
    v = e and _visit(conn, e, user)
    o = e and next((o for o in v["studies"] if o["study_id"] == study_id), None)
    plain = lambda x: trim(x or "").lower()  # noqa: E731
    if not o or v["note"] != note or [plain(x["text"]) for x in o["exam"]] != [plain(x) for x in exam]:
        return False
    said, changed = ". ".join(o["said"]), {x["field"] for x in o["exam"] if plain(x["text"]) != plain(x["drafted"])}
    if by_itself:
        return o["pick"] == "said" and text == trim(said) and not changed
    return text in [trim(t) for t in (said, *o["maybe"], *(f"{x['label']}: {x['text']}" for x in o["exam"] if x["text"] and (not x["held"] or x["field"] in changed)))]


@app.get("/encounters/{encounter_id}/scan-words")
def scan_words(encounter_id: UUID, user=Depends(auth.require_role("provider")), conn=conn_for):
    """This visit's scans that nobody has read, each with the words the physician already said about it. Reads nothing into the record."""
    e = conn.execute(ENCOUNTER + "%s", (encounter_id,)).fetchone()
    if not e:
        raise HTTPException(404, "encounter not found")
    audit.read(conn, "encounters", [e], "encounter_id")
    v = _visit(conn, e, user)
    return {"encounter_id": encounter_id, "mine": str(e["provider_id"]) == user["sub"], "patient_id": e["patient_id"], "status": e["status"], "date_of_service": e["date_of_service"],
            **v, "studies": [{k: x for k, x in o.items() if k != "read"} for o in v["studies"] if not o["read"]]}
