"""The chart remembers each eye: what is said of one eye today, against what is on file about the SAME eye.

A slip of one word ("right" for "left") made a note that was sound in itself and signed without a question: an implant that had become a cataract again (with
the operation ordered for the eye that had it), an injection in the eye that never had one, a pressure in an artificial eye. Every other check compares the
note with today's words, and there the slip is the word itself. Only the past can show it.

The visit assistant (listen.py) says it while the patient is still there. It is no question before signing and holds nothing up. The rules:
- It names both days and both wordings and never says which of them is wrong: that may be the old one.
- It changes nothing and offers no "swap the eyes": the mix-up may be one line only.
- Only what an eye cannot do by itself counts (`today`): what an eye may well do (the second eye gets its implant, too; the edema is gone) is never asked about.
- The newest word about an eye counts. So a signed note settles the matter for the next visits.
- What heals does count within `SOON` days: the ulcer of last week is not in the other eye this week.
The lists of what cannot go away are ours: an eye doctor must confirm them before real use.
"""
import datetime as dt
import re
from dataclasses import dataclass, field

from . import exam_details, unchanged
from . import scribe_review as sr

I = re.I
EYES = {"od": "Right eye", "os": "Left eye"}
OTHER = {"od": "os", "os": "od"}
SOON = 21                                                    # days in which an acute disease does not move to the other eye
VISITS = 30                                                  # how far back; the lists and the treatments reach back to the beginning

IMPLANT = re.compile(r"\b(?:(?<!phakic )(?:[ap]c[-/ ]?)?iols?|pseudo-?phak\w*|(?:lens|intraocular) implant|implant|intraocular lens|aphaki\w*|open capsule|capsulotomy|pco|posterior caps\w+ (?:opaci\w+|haze|fibrosis)|after-?cataract|secondary cataract|"
                     r"(?:s/?p|status post|after|prior|previous) (?:cataract (?:surgery|extraction|removal)|ce\b|phaco\w*))", I)
NATURAL = re.compile(r"\b(?:nuclear|ns|nsc|nss|cortical (?!(?:material|remnants?|fragments?))|cortical$|posterior sub-?capsular|psc|cataracts?|brunescen\w+|vacuoles?|(?<!pseudo-)phakic|sclerosis|sclerotic)\b", I)
ICL = re.compile(r"\b(?:phakic (?:iol|intraocular|lens implant)|icl|evo|implantable (?:collamer|contact))\b", I)
SURGERY = re.compile(r"\b(?:cataract (?:surgery|extraction|removal|operation)|phaco\w*)\b", I)
NOT_A_NEW_ONE = re.compile(r"\b(?:records?|notes?|report|after|post-?op\w*|s/?p|status post|follow|history|glasses|rule|exchange)\b", I)
SURGERIES = {"66982", "66983", "66984", "66987", "66988", "66989", "66991"}
NO_EYE = re.compile(r"(?<!kerato)\b(?:(?:ocular |eye )?prosthe(?:sis|tic(?: eye)?)\b(?! (?:lens|iris|contact|replacement|device|scleral))|(?:artificial|glass|false) eye|enucleat\w+|eviscerat\w+|anophthalm\w+|empty socket|(?:acquired )?absence of (?:the )?(?:right |left )?eye)", I)
NOTHING_THERE = re.compile(rf"{NO_EYE.pattern}|\b(?:absent|none|n/?a|not applicable|no (?:view|eye|globe)|unable|not (?:seen|examined|assessed|visible)|socket|shell|conformer)\b", I)
INSIDE = ("cornea", "anterior_chamber", "iris", "lens", "vitreous", "macula", "optic_nerve", "vessels", "periphery")
SEES = re.compile(r"\b20/\d|\b(?:cf|counting fingers|fingers)\b", I)
GLAUCOMA_SURGERY = re.compile(r"\b(?:661[67]\d|6617\d|66180|66183|0449t|0671t)\b|trabeculectomy|tube|shunt|xen|bleb", I)
_ACTUALLY = re.compile(r"\b(?:was|previously|formerly|from|prior|last (?:time|visit|year)|before)\b.*$", I)
CUP = re.compile(r"(?<![\d.])(?:0?\.\d{1,2}|1\.0)(?![\d%]|\s?(?:mm|dd|disc))", I)

# What stays in the eye it is in. Structure -> [(name, words)]. A finding that comes and goes belongs into PASSING.
STAYS = {f: [(n, re.compile(rf"\b(?:{w})", I)) for n, w in xs] for f, xs in {
    "lids": [("ptosis", r"ptosis"), ("lid lesion", r"(?:pearly |pigmented |raised )?(?:lesion|papilloma|nevus|bcc|basal cell)"), ("ectropion", r"ectropion"), ("entropion", r"entropion")],
    "conjunctiva": [("bleb", r"(?:filtering )?bleb\b"), ("pterygium", r"pterygi\w+"), ("tube", r"tube|plate"), ("symblepharon", r"symblephar\w+"), ("nevus", r"nevus")],
    "cornea": [("scar", r"scar|leukoma|(?:stromal |old )?opacit\w+"), ("guttata", r"guttat?ae?|guttae"), ("keratoconus", r"keratoconus|steep\w*|ectasia|cone\b|fleischer|vogt"), ("graft", r"graft|pkp?\b|dsaek|dmek|dalk"),
               ("band keratopathy", r"band kerat\w+"), ("LASIK flap", r"(?:lasik )?flap"), ("pterygium", r"pterygi\w+"), ("dystrophy", r"dystrophy")],
    "anterior_chamber": [("tube", r"tube|shunt")],
    "iris": [("iridotomy", r"(?:patent |open )?(?:l?pi\b|iridotomy|iridectomy)"), ("synechiae", r"(?:posterior )?synechiae?"), ("pseudoexfoliation", r"pseudo-?exfol\w+|pxf|pex\b"), ("iris defect", r"transillumination|tids?\b|coloboma|nevus|heterochromia")],
    "lens": [("pseudoexfoliation", r"pseudo-?exfol\w+|pxf|pex\b")],
    "vitreous": [("posterior vitreous detachment", r"pvd|posterior vitreous detachment|weiss"), ("silicone oil", r"silicone|oil\b"), ("asteroid hyalosis", r"asteroid")],
    "optic_nerve": [("notch or thin rim", r"notch\w*|thin(?:ning|ned)?\b|rim loss|excavat\w+"), ("pallor", r"pallor|pale\b|atroph\w+"), ("disc drusen", r"drusen"), ("tilted disc", r"tilt\w+"), ("peripapillary atrophy", r"ppa\b|peripapillary")],
    "macula": [("drusen", r"drusen"), ("epiretinal membrane", r"epiretinal|erm\b|pucker\w*|wrinkling"), ("macular hole", r"(?:full thickness |lamellar )?hole"), ("scar", r"scar\w*|disciform|fibrosis"), ("atrophy", r"atroph\w+|ga\b"), ("nevus", r"nevus")],
    "vessels": [("sclerosed vessels", r"sheath\w*|scleros\w+|collaterals?")],
    "periphery": [("lattice", r"lattice"), ("laser scars", r"(?:laser |prp |panretinal |photocoagulation |retinopexy )?scars?|prp\b|laser|retinopexy"), ("nevus", r"nevus|chrpe"), ("retinoschisis", r"\w*schisis"), ("scleral buckle", r"buckle"), ("cobblestone", r"cobblestone|paving")],
}.items()}
PASSING = {f: [(n, re.compile(rf"\b(?:{w})", I)) for n, w in xs] for f, xs in {
    "lids": [("chalazion or stye", r"chalazion|hordeolum|stye"), ("swelling", r"preseptal|cellulitis|laceration")],
    "conjunctiva": [("subconjunctival hemorrhage", r"sub-?conj\w* hem\w+|hemorrhage"), ("ciliary flush", r"ciliary|perilimbal")],
    "cornea": [("ulcer", r"infiltrat\w+|ulcer\w*"), ("epithelial defect", r"(?:epithelial )?defect|abrasion"), ("dendrite", r"dendrit\w+"), ("foreign body", r"foreign body|rust"), ("keratic precipitates", r"kps?\b|keratic")],
    "anterior_chamber": [("cell", r"cells?\b"), ("hyphema", r"hyphema|microhyphema"), ("hypopyon", r"hypopyon")],
    "vitreous": [("vitreous hemorrhage", r"hem\w+|vh\b"), ("vitritis", r"vitritis|cells?\b")],
    "macula": [("fluid or edema", r"fluid|edema|srf|irf|cme|dme"), ("hemorrhage", r"hem\w+")],
    "optic_nerve": [("disc swelling", r"swollen|edema|swelling|papill\w+"), ("disc hemorrhage", r"hem\w+")],
    "periphery": [("tear or detachment", r"tears?\b|(?:retinal )?detach\w+|\brd\b|hole")],
}.items()}
NOT_THERE_YET = re.compile(r"\b(?:needs?|may|might|consider\w*|plan\w*|candidate|schedul\w+|for|new|newly|now|start\w*|early|since|also|too|recent\w*|develop\w+)\b", I)      # "needs a DMEK graft", "1+ cell, new": the second eye has or gets it, too
TREATED = re.compile(r"\b(?:after|s/?p|status post|peel\w*|repair\w*|removed|excised|closed|resolved|gone)\b", I)                    # it is gone from the first eye, and the words say why
OPERATED = re.compile(r"\b(?:post[- ]?op\w*|s/?p|status post|surgery|operation|extraction|phaco\w*|conjunctivitis|pink ?eye)\b", I)      # beside these a passing finding may well be in the second eye now

# Diseases that stay in their eye. Code -> name; every other code counts for SOON days only, those in NEVER not at all.
LASTING = [(re.compile(c), n) for c, n in (
    (r"H35\.32", "wet macular degeneration"), (r"H35\.31", "dry macular degeneration"), (r"H40\.[1-6]", "glaucoma"), (r"H34", "retinal vascular occlusion"), (r"H18\.6", "keratoconus"), (r"H35\.34", "macular hole"), (r"H35\.37", "epiretinal membrane"),
    (r"H47\.[01]|H47\.2|H46", "optic nerve disease"), (r"H53\.0", "amblyopia"), (r"E(?:08|09|10|11|13)\.3[2-5]", "diabetic retinopathy"), (r"H17", "corneal scar"), (r"H02\.4", "ptosis"), (r"D31|C69", "tumor or nevus"), (r"H11\.0", "pterygium"),
    (r"H18\.5", "corneal dystrophy"), (r"H35\.41", "lattice degeneration"), (r"H21\.5|H21\.26", "iris defect"), (r"H44\.5|H54", "blind eye"))]
NEVER = re.compile(r"H25|H26|H28|H10|H01|H04|H02(?!\.4)|H52|H57|H53(?!\.0)|H27|H59|Z|R|T8|E(?:08|09|10|11|13)|H36|H43\.81|H40\.0")
INJECTED_FOR = re.compile(r"H35\.32|H34|E(?:08|09|10|11|13)\.3(?:\d.1|11|5)|H35\.(?:05|81|35|71|72)|H43\.[18]|H44|H30|H20|H33|H35\.0")       # known for the eye: its first injection is no surprise
SPEAKS_OF_AN_EYE = re.compile(r"\b(?:right|left|o\.?d|o\.?s|o\.?u|eyes?|revers\w+|swapp?\w*|mix\w*|lens|macula\w*|nerve|cup|cornea\w*|iris|vitreous|periphery|retina\w*)\b", I)


@dataclass(frozen=True)
class Past:
    """What is on file from before this visit. visits: newest first, {"on", "findings", "dx": [(code, eye)], "amended": [text]}; given: {"code", "name", "eye", "on"}; problems: {"code", "description", "eye", "on"}."""
    day: dt.date
    visits: list = field(default_factory=list)
    given: list = field(default_factory=list)
    problems: list = field(default_factory=list)


def _t(words) -> str:
    return exam_details._plain(str(words or "")[:2000].replace("’", "'").replace("‐", "-").replace("–", "-"))      # 2,000 letters: more is said about no structure, and every word is looked at with what stands around it


def _said(rx, words: str) -> bool:
    """The words name it and do not deny it."""
    return any(not exam_details._denied(words, *m.span()) for m in rx.finditer(words))


def lens(words) -> str | None:
    """"implant", "natural", or None: not said, or both (then nobody knows here)."""
    t = _t(words)
    if ICL.search(t):
        return None
    if re.search(r"cataracts?\b.*\b(?:surger\w*|extract\w+|remov\w+|operat\w+)|\b(?:post|after|since|following|history|hx|pod)\b.*cataract", t, I):
        t = re.sub(r"\bcataracts?\b", " ", t, flags=I) if not _said(IMPLANT, t) else t        # the operation, not the disease
    one, own = _said(IMPLANT, t), _said(NATURAL, re.sub(r"(?:after-?|secondary )cataract|" + IMPLANT.pattern, " ", t, flags=I))
    return "implant" if one and not own else "natural" if own and not one else None


def cup(words) -> float | None:
    t = _ACTUALLY.sub("", _t(words))
    if re.search(r"\brim\b[^,;.]*?0?\.\d", t, I):
        return None                                              # the rim's width, not the cup
    found = [float(x) for x in CUP.findall(t)]
    return max(found) if found else None


def grade(words) -> float | None:
    """The cataract's grade."""
    t = _t(words)
    if lens(t) != "natural":
        return None
    found = [float(a) for a in re.findall(r"(?<![\w.])(?:\d-)?(\d(?:\.5)?)\+", t)]
    return max(found) if found else .5 if re.search(r"\btrace\b", t, I) else None


def _tags(rules, words) -> set:
    t = _t(words)
    return {n for n, rx in rules if _said(rx, t)}


def _lasting(code: str) -> str | None:
    return next((n for rx, n in LASTING if rx.match(code)), None)


def _of(eye: str | None, text: str = "") -> set:
    """Which eyes a row is about; from its words when it names none ("Acquired absence of right eye", NA)."""
    if eye in ("OD", "OS", "OU"):
        return {"od", "os"} if eye == "OU" else {eye.lower()}
    return {s.lower() for s in sr.sides(text or "")} & {"od", "os"}


def _short(words) -> str:
    w = " ".join(str(words).split())
    return f'"{w[:89] + "…" if len(w) > 90 else w}"'


def _done(procedures) -> list[tuple[str, str, str]]:
    from . import treatments
    return [(x["code"], x["name"], x["eye"].lower()) for x in treatments.done(procedures) if x["eye"] in ("OD", "OS")]


def _cataract(g: dict) -> bool:
    return g["code"] in SURGERIES or not g["code"] and bool(SURGERY.search(g["name"]))


# "cataract both eyes, right one done": the word cataract is no proof that the eye still has its own lens
ONE_DONE = re.compile(r"\b(?:done|operated|s/?p|status post|post[- ]?op\w*|after|surgery|extraction|removed|first|second|(?:last|\w+) (?:week|month|year)s? ago|last (?:week|month|year)|in 20\d\d)\b", I)


def _own_lens(note, billing, orders, e: str, both: bool) -> list[str]:
    """What today says about the lens of an eye that only an eye with its own lens can have."""
    out = [_short(note[f"lens_{e}"])] if lens(note.get(f"lens_{e}")) == "natural" else []
    settled = ONE_DONE.search(str(note.get("assessment_text") or "")) or re.search(r"\b(?:done|operated|second|last week)\b", str(note.get("plan_text") or ""), I)
    out += [f"the diagnosis {d.code} ({d.description})" for d in billing.icd10_codes if not settled and (both or len(_of(d.eye, d.description)) == 1) and re.match(r"H25|H26\.[0-3]|H26\.[89]", d.code) and e in _of(d.eye, d.description)]
    out += [f"{name.lower()} on the claim" for code, name, x in _done(billing.procedures) if code in SURGERIES and x == e]
    return out + [f"the order {_short(o.title)}" for o in orders or [] if SURGERY.search(o.title) and not NOT_A_NEW_ONE.search(o.title) and e in _of(o.eye, o.title)]


def today(findings, billing, orders, past: Past | None) -> list[dict]:
    """Every line where today's note and the chart cannot both be right about one eye: {"eye", "what", "then", "on", "now"}. Never which of them is wrong."""
    if past is None:
        return []
    note = findings if isinstance(findings, dict) else findings.model_dump()
    sound = [v for v in past.visits if not any(SPEAKS_OF_AN_EYE.search(a) for a in v["amended"])]          # a visit whose eyes were corrected afterwards proves nothing
    given = [{**g, "eyes": _of(g["eye"])} for g in past.given if g["on"] <= past.day]
    out: list[dict] = []

    def add(e, what, then, on, now):
        if not any((x["eye"], x["what"]) == (EYES[e], what) for x in out):
            out.append({"eye": EYES[e], "what": what, "then": then, "on": str(on), "now": now})

    def last(k, ok=lambda w: str(w).strip()):
        return next(((v["findings"][k], v["on"]) for v in sound if v["findings"].get(k) and ok(v["findings"][k])), (None, None))

    # an artificial eye has nothing inside it
    gone = {}
    for e in EYES:
        found = [(v["on"], _short(w)) for v in sound for k, w in v["findings"].items() if k.endswith("_" + e) and w and _said(NO_EYE, _t(w)) and not sr.PLANNED.search(str(w))]
        found += [(p["on"], _short(p["description"])) for p in past.problems if (re.match(r"Z90\.01|Z97\.0|Q11\.[01]", p["code"] or "") or NO_EYE.search(p["description"] or "")) and e in _of(p["eye"], p["description"] or "")]
        found += [(g["on"], g["name"].lower()) for g in given if e in g["eyes"] and (re.match(r"651[01]\d|6509[13]", g["code"] or "") or NO_EYE.search(g["name"]))]
        seen = next((v["on"] for v in sound if any(v["findings"].get(f"{f}_{e}") and not NOTHING_THERE.search(_t(v["findings"][f"{f}_{e}"])) for f in INSIDE)), None)
        if found and (seen is None or seen <= max(found)[0]):
            gone[e] = max(found)
            on, then = gone[e]
            now = [f"{unchanged.WORDS.get(f, f)} {_short(note[f'{f}_{e}'])}" for f in INSIDE if note.get(f"{f}_{e}") and note.get(f"{f}_{e}") != note.get(f"{f}_{OTHER[e]}") and not NOTHING_THERE.search(_t(note[f"{f}_{e}"]))]
            # ("Cornea clear both eyes" is a habit of speech, not a finding of the eye that is gone)
            now += [f"a pressure of {note[f'iop_{e}']}"] if note.get(f"iop_{e}") is not None else []
            now += [f"vision {note[k]}" for k in (f"va_cc_{e}", f"va_sc_{e}") if note.get(k) and SEES.search(_t(note[k]))][:1]
            now += [f"{name.lower()} today" for code, name, x in _done(billing.procedures) if x == e and re.match(r"6[567]\d\d\d", code) and not re.match(r"67[789]", code)]
            if now:
                add(e, "artificial eye", then, on, ", ".join(now[:4]))

    # an implant does not turn back into a lens
    was = {}
    for e in EYES:
        w, on = last(f"lens_{e}", lens)
        said = [(on, 0, lens(w), _short(w))] if w else []
        said += [(g["on"], 2, "implant", "cataract surgery") for g in given if e in g["eyes"] and _cataract(g)]
        said += [(p["on"], 1, "implant", _short(p["description"])) for p in past.problems if (re.match(r"Z96\.1", p["code"] or "") or re.search(r"\bpseudophaki", p["description"] or "", I)) and e in _of(p["eye"], p["description"] or "")]
        said += [(v["on"], 1, "implant", f"the diagnosis {c}") for v in sound for c, x in v["dx"] if c.startswith("Z96.1") and e in _of(x)]
        was[e] = max(said, default=(None, 0, None, None), key=lambda x: (x[0] or dt.date.min, x[1]))
    for e in EYES if not gone else ():
        on, _, state, words = was[e]
        o = OTHER[e]
        if state == "implant" and (now := _own_lens(note, billing, orders, e, was[o][2] == "implant")):
            add(e, "lens", f"an implant, {words}" if words[0] == '"' else words, on, ", ".join(now))
        elif state == "implant" and was[o][2] == "natural" and lens(note.get(f"lens_{o}")) == "implant" and note.get(f"lens_{e}") and lens(note[f"lens_{e}"]) != "implant":
            add(e, "lens", f"an implant, {words}" if words[0] == '"' else words, on, _short(note[f"lens_{e}"]))
        elif state == "natural" and any(code == "66821" and x == e for code, _, x in _done(billing.procedures)):
            add(e, "lens", f"its own lens, {words}", on, "laser capsulotomy, which needs one")
        elif state == "natural" and lens(note.get(f"lens_{e}")) == "implant" and not any(e in g["eyes"] and _cataract(g) for g in given) and (mine := [g["on"] for g in given if o in g["eyes"] and _cataract(g) and (past.day - g["on"]).days <= 90]):
            add(e, "lens", f"its own lens, {words}, and the only cataract surgery on file was in the {EYES[o].lower()}", max(mine), _short(note[f"lens_{e}"]))
    for e in EYES:
        if any(x["what"] == "lens" and x["eye"] == EYES[OTHER[e]] for x in out) and was[e][2] == "natural" and lens(note.get(f"lens_{e}")) == "implant":
            add(e, "lens", f"its own lens, {was[e][3]}", was[e][0], _short(note[f"lens_{e}"]))
    graded = {e: last(f"lens_{e}", grade) for e in EYES}
    if not out and all(w for w, _ in graded.values()) and all(grade(note.get(f"lens_{e}")) for e in EYES):
        a, b = (grade(graded[e][0]) - grade(note[f"lens_{e}"]) for e in EYES)
        x, y = grade(graded["od"][0]) - grade(graded["os"][0]), grade(note["lens_od"]) - grade(note["lens_os"])
        if a * b < 0 and x * y < 0 and min(abs(a), abs(b)) >= .5 and abs(a) + abs(b) >= 2:
            for e in EYES:
                add(e, "cataract", _short(graded[e][0]), graded[e][1], _short(note[f"lens_{e}"]))

    # a cup does not get smaller (but it does after an operation that takes the pressure down)
    cups = {e: (*last(f"optic_nerve_{e}", cup), note.get(f"optic_nerve_{e}")) for e in EYES}
    fell = {e: cup(w) - cup(now) if w and now and cup(now) else 0 for e, (w, _, now) in cups.items()}
    for e in EYES:
        if (fell[e] >= .295 or fell[e] >= .195 and fell[OTHER[e]] <= -.195) and not any(e in g["eyes"] and g["on"] >= cups[e][1] and GLAUCOMA_SURGERY.search(f"{g['code'] or ''} {g['name']}") for g in given):
            for x in (e, OTHER[e]):
                if x == e or fell[x] <= -.195:
                    add(x, "cup", _short(cups[x][0]), cups[x][1], _short(cups[x][2]))

    # an eye that saw nothing reads no letters
    for e in EYES:
        w, on = next(((v["findings"][k], v["on"]) for v in sound for k in (f"va_cc_{e}", f"va_sc_{e}") if v["findings"].get(k)), (None, None))
        now = next((note[k] for k in (f"va_cc_{e}", f"va_sc_{e}") if note.get(k) and SEES.search(_t(note[k]))), None)
        if w and now and re.search(r"\bNLP\b|\bno light perception\b", w, I):
            add(e, "vision", _short(w), on, _short(now))

    # every injection so far was in the other eye, and nothing on file says why this one would need it
    done = _done(billing.procedures)
    shots = lambda e: [g["on"] for g in given if e in g["eyes"] and (g["code"] == "67028" or not g["code"] and re.search(r"intra-?vitreal", g["name"], I))]      # noqa: E731
    for e in EYES:
        o = OTHER[e]
        known = [c for v in past.visits for c, x in v["dx"] if e in _of(x)] + [p["code"] or "" for p in past.problems if e in _of(p["eye"], p["description"] or "")]
        if {x for code, _, x in done if code == "67028"} == {e} and shots(o) and not shots(e) and not any(INJECTED_FOR.match(c) for c in known):
            add(e, "injection", f"so far only the {EYES[o].lower()} ({len(shots(o))} on file), last", max(shots(o)), "this eye")
        if any(code == "66821" and x == e for code, _, x in done) and (twice := [g["on"] for g in given if e in g["eyes"] and g["code"] == "66821"]):
            add(e, "laser capsulotomy", "done", max(twice), "done again")

    # what stays in its eye is now gone from it, and is in the other one
    soon = sound[0]["on"] if sound and (past.day - sound[0]["on"]).days <= SOON else None
    words_now = " ".join(str(note.get(k) or "") for k in ("assessment_text", "plan_text")) + " ".join(d.description for d in billing.icd10_codes)
    calm = soon and not OPERATED.search(" ".join([words_now, *(str(sound[0]["findings"].get(k) or "") for k in ("assessment_text", "plan_text"))])) and not any(g["on"] >= soon and unchanged._changes(g["code"], g["name"]) for g in given)
    for f in unchanged.ne.WHOLE:
        for e in EYES:
            o = OTHER[e]
            (here, on), (there, _) = last(f"{f}_{e}"), last(f"{f}_{o}")
            a, b = note.get(f"{f}_{e}"), note.get(f"{f}_{o}")
            if not here or not b or NOT_THERE_YET.search(_t(b)) or a and TREATED.search(_t(a)):
                continue
            changed = any(g["on"] >= on and g["eyes"] & {e, o} and f in unchanged._changes(g["code"], g["name"]) for g in given) or any(f in unchanged._changes(c, n) for c, n, _ in done)
            moved = _tags(STAYS.get(f, ()), here) - _tags(STAYS.get(f, ()), there) - _tags(STAYS.get(f, ()), a) & _tags(STAYS.get(f, ()), b) if there and a and not changed else set()
            if calm and on == soon:
                moved |= _tags(PASSING.get(f, ()), here) - _tags(PASSING.get(f, ()), there) - _tags(PASSING.get(f, ()), a) & _tags(PASSING.get(f, ()), b)
            if moved and not (f == "optic_nerve" and any(x["what"] == "cup" for x in out)):
                name = unchanged.WORDS.get(f, f)
                add(e, name, _short(here), on, _short(a) if a else "nothing said")
                add(o, name, _short(there) if there else "nothing said", on, _short(b))

    # a disease of one eye is now only in the other one
    of: dict[str, dict] = {}                                                                  # disease -> eye -> (day, words)
    for v in reversed(sound):
        for c, x in v["dx"]:
            for e in _of(x):
                n = _lasting(c)
                if n or calm and v["on"] == soon and not NEVER.match(c):
                    of.setdefault(n or c[:5], {})[e] = (v["on"], c)
    for p in past.problems:
        for e in _of(p["eye"], p["description"] or "") if _lasting(p["code"] or "") else ():
            of.setdefault(_lasting(p["code"]), {}).setdefault(e, (p["on"], p["code"]))
    now_: dict[str, dict] = {}
    # "converted to wet AMD in the left eye as well": the second eye has it now, and says so
    second = re.search(r"\b(?:as well|too|also|new|newly|now|conver\w+|onset|develop\w+|first|since|remains?|start\w*|second eye|fellow|other eye)\b", str(note.get("assessment_text") or ""), I)
    # "amblyopia, patching the left eye": the eye that is named is the good one
    lazy = re.search(r"\b(?:patch\w*|atropine|occlu\w+|penali[sz]\w+|sound|good|better|stronger|bangerter|filter|cover\w*|dominant|fog\w*|prefer\w*|fixat\w+)\b", words_now, I)
    for d in billing.icd10_codes if not second else ():
        if lazy and d.code.startswith("H53.0"):
            continue
        for e in _of(d.eye):
            now_.setdefault(_lasting(d.code) or d.code[:5], {})[e] = d
    for n, eyes in now_.items():
        if len(eyes) == 1 and len(of.get(n, {})) == 1 and (e := next(iter(eyes))) not in of[n]:
            o = OTHER[e]
            name = n if _lasting(eyes[e].code) else eyes[e].description
            add(e, name if len(name) < 60 else n, f"{of[n][o][1]} on file, only for the {EYES[o].lower()}", of[n][o][0], f"{eyes[e].code} only for this eye")
    return out


def history(conn, e) -> Past:
    """The signed visits before this one, the treatments on the chart and its problems. Logged as read, once per half hour while the draft is open."""
    from . import audit
    pid, day = e["patient_id"], e["date_of_service"]
    cols = ", ".join(f"f.{k}" for k in (*unchanged.FIELDS, "va_sc_od", "va_sc_os", "va_cc_od", "va_cc_os", "iop_od", "iop_os", "assessment_text", "plan_text"))
    with audit.again(conn):
        rows = audit.read(conn, "encounters", conn.execute(
            f"SELECT e.encounter_id, e.date_of_service, {cols} FROM encounters e LEFT JOIN clinical_findings f ON f.encounter_id = e.encounter_id WHERE e.patient_id = %s AND e.encounter_id <> %s AND e.status IN ('signed', 'billed') "
            "AND (e.date_of_service < %s OR (e.date_of_service = %s AND e.signed_at < coalesce(%s, now()))) ORDER BY e.date_of_service DESC, e.signed_at DESC NULLS LAST LIMIT %s",
            (pid, e["encounter_id"], day, day, e["signed_at"], VISITS)).fetchall(), "encounter_id")
        notes = audit.read(conn, "notes", conn.execute("SELECT note_id, encounter_id, kind, content FROM notes WHERE encounter_id = ANY(%s) AND kind IN ('signed', 'amendment') ORDER BY version",
                                                       ([r["encounter_id"] for r in rows],)).fetchall(), "note_id") if rows else []
        given = audit.read(conn, "treatments", conn.execute("SELECT treatment_id, code, name, eye, drug, done_on FROM treatments WHERE patient_id = %s AND removed_at IS NULL ORDER BY done_on, treatment_id", (pid,)).fetchall(), "treatment_id")
        known = audit.read(conn, "problems", conn.execute("SELECT problem_id, code, description, eye, recorded_at::date AS on FROM problems WHERE patient_id = %s AND status <> 'mistake' ORDER BY recorded_at DESC, problem_id", (pid,)).fetchall(), "problem_id")
    of = lambda r, kind: [n["content"] for n in notes if n["encounter_id"] == r["encounter_id"] and n["kind"] == kind]      # noqa: E731
    return Past(day, [visit(r["date_of_service"], r, next(iter(of(r, "signed")), None), of(r, "amendment")) for r in rows], [{"code": g["code"], "name": g["name"], "eye": g["eye"], "drug": g["drug"], "on": g["done_on"]} for g in given], known)


def visit(on, findings: dict, note: dict | None, amendments: list[dict]) -> dict:
    return {"on": on, "findings": findings, "dx": [(d["code"], d["eye"]) for d in ((note or {}).get("billing") or {}).get("icd10_codes") or []],
            "amended": [a.get("text") or "" for a in amendments if not {"glasses", "billing_codes"} & a.keys()]}

