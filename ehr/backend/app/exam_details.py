"""What an exam finding LOST or SWAPPED against the very words it cites.

Why: scribe_review.check_finding asks when a finding holds something the dictation did not say (a new number, a new
severity). It did not ask when the finding dropped or exchanged what was said: "one plus cell and two plus flare" filed as
"deep and quiet", an afferent defect filed as "round and reactive", "2+ cell, 1+ flare" for "1+ cell, 2+ flare" (the same two
numbers) or a notch moved from inferior to superior were all signed without a question.

Rules:
- Pure and deterministic. It only ever ADDS a question and never says which side is right.
- Three things are compared: abnormal findings that are missing (FINDINGS), the grade of each finding ("2+ cell"), and words
  of place that exclude each other (GROUPS: superior / inferior, subretinal / intraretinal ...).
- Only what is said plainly, now, about this eye. Denied, past and hedged words are left out; a quote that corrects itself is
  not compared, scribe_review looks at those.
- A finding the note holds under another structure of the same eye is filed (a hemorrhage in vessels instead of macula).
- What coverage.py already asks about (hemorrhage, fluid, ulcer, tear ...) is not asked about twice, unless the filed value
  is normal in every word.
- Silence is not proof. The physician's own later wording is judged only where the draft was asked about.
"""
import re

from . import agreement, coverage, scribe_review as sr

CODE = "exam_detail"
I = re.I


def _row(name, said, held=""):
    """What to call it | how physicians say it | how else a note may hold it."""
    return name, re.compile(rf"\b(?:{said})\b", I), re.compile(rf"\b(?:{said}{'|' + held if held else ''})\b", I)


MA = _row("microaneurysms", r"microaneurysms?|mas?")
EXUDATE = _row("exudate", r"exudates?", r"exud\w*|he")
SCAR = _row("scar", r"scars?|scarring", r"scar\w*|opacit\w+|fibro\w+|disciform|laser\w*|prp")
DRUSEN = _row("drusen", r"drusen")
NEVUS = _row("nevus", r"na?evus")
ATROPHY = _row("atrophy", r"atroph\w+", r"ga|ppa|pallor|pale|thin\w*")
LEAK = _row("leak", r"seidel\W?s? positive|positive seidel\W?s?|leak\w*", r"seidel ?\+|\+ ?seidel")
EDEMA = _row("edema", r"o?edema")       # coverage.py asks when it is missing; here only its grade counts

# Findings a note may hold under another structure of the same eye, and which structures go together. Nothing else counts as filed
# there: "PCO haze" on the lens is not the haze of the cornea.
MOVES = {"exudate", "microaneurysms", "cotton wool spots", "keratic precipitates", "synechiae", "redness", "discharge", "blepharitis", "meibomian gland dysfunction",
         "leak", *(n for n, _ in coverage.LESION_RX)}
TOGETHER = ({"macula", "vessels", "periphery", "optic_nerve"}, {"lids", "conjunctiva"}, {"cornea", "anterior_chamber", "iris", "lens"})

FINDINGS = {
    "lids": [_row("ptosis", r"ptosis(?! (?:repair|surgery))|droop\w*"), _row("chalazion", r"chalazi\w+"), _row("stye", r"hordeol\w+|styes?"),
             _row("blepharitis", r"blepharitis|scurf|collarettes?", r"mgd|crust\w*|meibom\w*"), _row("meibomian gland dysfunction", r"meibomian gland (?:dysfunction|disease)|mgd", r"meibom\w*|blepharitis"),
             _row("ectropion", r"ectropion"), _row("entropion", r"entropion"), _row("trichiasis", r"trichiasis"), _row("lesion", r"lesions?|mass|nodules?|papilloma", r"bcc|carcinoma|cyst|chalazi\w+"),
             _row("lid retraction or lag", r"(?:lid )?(?:retraction|lag)"), _row("loss of lashes", r"madarosis", r"lash loss|loss of lashes"), _row("ulceration", r"ulcerat\w+"),
             _row("swelling", r"swell\w*|swollen", r"o?edema\w*|cellulitis|chalazi\w+"), _row("redness", r"erythema\w*|redness", r"red|hypera?emi\w+|cellulitis")],
    "conjunctiva": [_row("injection", r"injection(?! site)|injected", r"inj|hypera?emi\w+|red(?:ness)?"), _row("pterygium", r"pterygi\w+"), _row("symblepharon", r"symblephar\w+"), _row("pinguecula", r"pinguecul\w+"), _row("chemosis", r"chemosis|chemotic"),
                    _row("follicles", r"follic\w+"), _row("papillae", r"papillae|papillary", r"gpc"), _row("discharge", r"discharge(?! instruct\w+)", r"mucus|purulen\w+|tearing|epiphora|watering"), LEAK],
    "cornea": [_row("punctate staining", r"punctate|spk|pek|pee", r"stain\w*|epitheliopathy|erosions?"), _row("keratic precipitates", r"keratic precipitates?|kps?"), _row("abrasion", r"abrasions?", r"epithelial defect"), SCAR,
               _row("opacity", r"opacit\w+", r"scar\w*|haz\w+|infiltrate"), _row("haze", r"haz[ey]\w*", r"opacit\w+|cloud\w+"), _row("guttata", r"gutt\w+", r"fuchs\w*"), _row("thinning", r"thinning|thinned", r"thin|melt\w*"),
               _row("foreign body", r"foreign bod(?:y|ies)(?! (?:removal|sensation|was removed))", r"fb"), _row("bullae", r"bullae|bullous"), _row("rust ring", r"rust ring", r"rust"), _row("folds", r"striae|descemet\W?\w* folds?", r"folds?"), LEAK],
    "anterior_chamber": [_row("cell", r"cells?", r"wbcs?|rbcs?|c/f|reaction|rxn"), _row("flare", r"flare", r"c/f|reaction|rxn"), _row("shallow", r"shallow|narrow", r"van herick\w*|vh"), _row("fibrin", r"fibrin\w*"),
                         _row("microhyphema", r"micro-?hyphema", r"\w*hyphema|rbcs?")],
    "iris": [_row("rubeosis", r"rubeosis|nvi", r"nv|neovasc\w+|new vessels"), _row("synechiae", r"synech\w+", r"pas|ps"), ATROPHY, _row("transillumination defects", r"transillumination\w*", r"tids?"), NEVUS, _row("iris bombe", r"bomb[eé]"), _row("prolapse", r"prolaps\w+", r"incarcerat\w+")],
    "lens": [_row("nuclear sclerosis", r"nuclear(?: scler\w+)?|nsc?", r"scler\w+|cataracts?"), _row("cortical change", r"cortical", r"cs|cc|cort"), _row("posterior subcapsular change", r"posterior subcapsular|psc"),
             _row("dense cataract", r"(?:white|mature|hypermature|brunescent) cataract", r"white|\w*mature|brunesc\w+"), _row("cataract", r"cataracts?(?! (?:surgery|extraction|incision|wound|operation))", r"nsc?|scler\w+|nuclear|cortical|psc|c[sc]|brunesc\w+"), _row("capsule opacity", r"(?:posterior )?capsul\w+ (?:opaci\w+|haz\w+)|pco", r"opacif\w+|haze"),
             _row("unstable lens", r"dislocat\w+|sublux\w+|phacodonesis", r"decent\w+"), _row("artificial lens", r"pseudophak\w+|intraocular lens|posterior chamber lens", r"\w*iol|pcio|implant"), _row("posterior polar cataract", r"posterior polar", r"ppc|polar"), _row("aphakia", r"aphak\w+")],
    "vitreous": [_row("cell", r"cells?", r"vitritis"), _row("posterior vitreous detachment", r"pvd|posterior vitreous detachment|weiss ring", r"vitreous detachment|weiss"), _row("haze", r"haz[ey]|vitritis", r"cells?"),
                 _row("syneresis", r"syneresis"), _row("silicone oil", r"silicone oil", r"oil"), _row("gas", r"gas bubble", r"gas|sf6|c3f8"), _row("pigment", r"pigment\w*|tobacco dust|shafer\W?s? (?:sign )?positive|positive shafer\W?s?", r"shafer\W?s?|tobacco")],
    "macula": [DRUSEN, EXUDATE, _row("epiretinal membrane", r"epiretinal membrane|erm|pucker", r"membrane"), ATROPHY, _row("cystic change", r"cysts?|cystic|cystoid", r"cme|o?edema|irf|intraretinal fluid"),
               _row("thickening", r"thicken\w+", r"thick|o?edema|dme|cme"), MA, _row("pigment change", r"(?:pigment\w*|rpe) (?:change\w*|mottling|alteration\w*|clump\w*|disruption)|mottling", r"rpe|pigment\w*|mottl\w+"),
               SCAR, _row("pigment epithelial detachment", r"ped|pigment epithelial detachment"), _row("lamellar hole", r"lamellar (?:macular )?hole", r"lamellar|lmh"), _row("vitreomacular traction", r"vitreomacular traction|vmt", r"traction"), _row("maculopathy", r"(?:bull\W?s eye )?maculopathy", r"bull\W?s eye|atroph\w+|toxicity")],
    "optic_nerve": [_row("pallor", r"pallor|pale", r"atroph\w+"), _row("notching", r"notch\w*"), _row("swelling", r"swell\w*|swollen|blurred", r"o?edema\w*|blur\w*|elevat\w*|papill\w+"), _row("thinning", r"thinn\w+", r"thin|notch\w*|loss"),
                    _row("cupping", r"cupping|cupped", r"cup|c/?d|0?\.\d+"), DRUSEN, ATROPHY],
    "vessels": [_row("narrowing", r"attenuat\w+|narrow\w+"), _row("tortuosity", r"tortuo\w+"), _row("sheathing", r"sheath\w+"), _row("nicking", r"nicking"), _row("cotton wool spots", r"cotton[- ]wool(?: spots?)?", r"cws"),
                MA, EXUDATE, _row("venous beading", r"beading"), _row("plaque", r"plaques?|embol\w+", r"hollenhorst"), _row("IRMA", r"irma")],
    "periphery": [_row("lattice", r"lattice"), _row("hole", r"holes?", r"breaks?"), _row("tear", r"tears?", r"breaks?|hst"), SCAR, NEVUS, _row("schisis", r"\w*schisis"), DRUSEN,
                  _row("raised or orange lesion", r"elevated|orange pigment|lipofuscin", r"elevat\w*|raised|orange|dome\w*|thick\w*")],
    "pupils": [_row("afferent defect", r"(?:relative )?afferent (?:pupillary )?defect|r?apd|marcus gunn"), _row("irregular", r"irregular|peaked|corectopia"), _row("not reactive", r"non-?reactive|unreactive|not reactive|fixed", r"nr"),
               _row("sluggish", r"sluggish\w*|poorly reactive", r"slow\w*|minimal\w*"), _row("unequal", r"anisocoria|unequal")],
    "visual_fields": [_row("defect", r"defects?|constrict\w+|scotomas?|hemianop\w+|quadrantanop\w+|loss|arcuate|nasal steps?", r"\w*anop\w+|hh|restrict\w+|reduced|deficits?|step|depress\w+|cut|altitudinal")],
    "eom": [_row("deficit", r"deficits?|limit(?:ed|ation)\w*|restrict\w+|underaction|pals\w+|unable to \w+", r"-\s?\d|(?:ab|ad)duction|limit\w*|pares\w+|weak\w*"), _row("nystagmus", r"nystagmus")],
}

# Words of one group exclude each other. Asked only when the value has one its quotes never say and the quotes have another.
GROUPS = [{n: re.compile(rf"\b(?:{p})\b", I) for n, p in g.items()} for g in (
    {"superior": r"superior\w*|supero\w+|upper|(?<!as )above|(?-i:[RL]?UL|ST|SN)", "inferior": r"inferior\w*|infero\w+|lower|below|(?-i:[RL]?LL|IT|IN)"},
    {"nasal": r"\w*nasal(?:ly)?|(?-i:SN|IN)", "temporal": r"\w*temporal(?:ly)?|(?-i:ST|IT)"},
    {"central": r"(?:para)?central(?:ly)?(?! retinal| serous)", "peripheral": r"(?:mid-?)?peripheral(?:ly)?"},
    {"involving the center": r"(?<!non-)(?<!non )(?:fovea\w*|cent(?:er|re|ral))[- ]involv\w+|involv\w+ the (?:fovea|cent(?:er|re))", "sparing the center": r"spar(?:es|ed|ing)|non-? ?center[- ]involv\w+"},
    {"full thickness": r"full[- ]thickness|ftmh", "lamellar": r"lamellar"},
    {"hard": r"hard", "soft": r"soft"},
    {"subretinal": r"subretinal|srf", "intraretinal": r"intraretinal|irf", "preretinal": r"preretinal|subhyaloid"},
)]

_AC, _VIT = re.compile(r"\b(?:ac|a/c|(?:anterior )?chamber)\b", I), re.compile(r"\bvit(?:reous|real)?\b", I)
CHAMBERS = {"anterior_chamber": (_AC, _VIT), "vitreous": (_VIT, _AC)}
GRADE = re.compile(r"(?<![\w.])(?:(?:\d-)?\d(?:\.5)?\+|trace\b)", I)
EARLIER = re.compile(r"\b(?:last (?:week|month|visit|time)|previous\w*|before|ago|prior)\b", I)       # a grade said of an earlier visit
NEG = re.compile(r"\b(?:no|not|\w+n['’]t|without|zero|(?<![\d.])0(?= [a-z])|lacks?|lack of|negative for|free of|denies|never|neither|nor|rule[ds]? out|look(?:ed|ing)? for|check(?:ed|ing)? for|risk of)\b", I)
NEG_ENDS = re.compile(r"[;:.]|\b(?:but|with|however|except|there is|there are|has|have|shows?|now)\b", I)
GONE = re.compile(r"\W{0,2}(?:\w+ ){0,2}?(?:absent|none|resolved|gone|healed|closed|cleared|re-?epitheliali[sz]ed|negative)\b", I)
CUP = re.compile(r"(?<![\d.])0?\.\d+")
RIM = re.compile(r"\brim\b[^,;.]{0,12}0?\.\d+", I)
SCALE = re.compile(r"\b(?:herick|vh|frisen|shaffer|spaeth|efron|oxford|locs\w*)\W*(?:is |of )?$", I)       # "van Herick grade 2" is not "2+"
_V = r"(?:(?:\d-)?\d(?:\.5)?\+|trace\b|0?\.\d+)"
# "cell was 2+, now trace", "from 0.5 last year to 0.6": the first value is not today's. "0.8, was 0.6 before": the second is not.
WAS = re.compile(rf"\b(was|had|from)\b([^.;+]{{0,30}}?)(?<![\w.]){_V}(?=(?:[^.;]|\.(?=\d)){{0,40}}?\b(?:now|today|currently|to)\b(?:[^.;]|\.(?=\d)){{0,20}}?(?<![\w.]){_V})", I)
BEFORE = re.compile(rf"\bwas {_V}(?= (?:before|previously|last|earlier|\w+ (?:weeks?|months?|years?) ago))", I)
PLACED = re.compile(r"\b(?:present|(?:para)?central\w*|superior\w*|inferior\w*|supero\w+|infero\w+|nasal\w*|temporal\w*|peripheral\w*|at \w+ o.?clock|from \w+ to)\b", I)
PLUS = {"zero": "0", "one": "1", "two": "2", "three": "3", "four": "4"}
_N = r"(one|two|three|four|[1-4])"
_N0 = r"(zero|one|two|three|four|[0-4])"


def _plain(text: str) -> str:
    """Every grade in one form: "one to two plus" = "1-2+", "2 and a half plus" = "2.5+", "tr" = "trace"."""
    d = lambda x: PLUS.get(x.lower(), x)       # noqa: E731
    t = re.sub(r"(?<![\w+])\+ ?([1-4])\b", r"\1+", re.sub(r"(?<=[a-z])(?=[1-4]\+)", " ", text, flags=I))       # "+2 NS", "NS2+"
    t = re.sub(rf"\bgrade {_N}(?!\+| ?plus|\w)", lambda m: m[0] if SCALE.search(t[max(0, m.start() - 20):m.start()]) or re.match(r"\W*(?:van )?(?:herick|frisen|shaffer|spaeth)", t[m.end():], I) else f"{d(m[1])}+", t, flags=I)
    t = re.sub(rf"(?<!from )\b{_N0}(?: ?plus|\+)? ?(?:to|-) ?{_N} ?(?:plus\b|\+)", lambda m: f"{d(m[1])}-{d(m[2])}+", t, flags=I)
    t = re.sub(rf"\b{_N} and a half ?(?:plus\b|\+)", lambda m: f"{d(m[1])}.5+", t, flags=I)
    t = re.sub(rf"\b{_N}(\.5)? ?(?:plus\b|\+)", lambda m: f"{d(m[1])}{m[2] or ''}+", t, flags=I)
    return re.sub(r"\btr\b\.?", "trace", t, flags=I)


def _today(text: str) -> str:
    return BEFORE.sub("was", WAS.sub(r"\1\2", text))


def _denied(text: str, a: int, b: int) -> bool:
    neg = next(reversed(list(NEG.finditer(text[:a]))), None)
    between = text[neg.end():a] if neg else ""
    if "," in between and not re.search(r"\b(?:or|nor)\b", text[neg.end():b + 60], I) and PLACED.search(between.rsplit(",", 1)[1] + text[a:b + 25].split(",")[0]):
        neg = None                                      # "No edema, SPK inferiorly": a new finding, with its place
    if neg and not NEG_ENDS.search(text[neg.end():a]) and not GRADE.search(text[neg.end():a]):
        return True
    if re.match(r"\W{0,2}(?:which )?(?:is |has |have |are )?(?:now |all |since |fully |completely )+(?:resolved|gone|healed|closed|cleared|re-?epitheliali[sz]ed)\b", text[b:], I):
        return True                                     # "epithelial defect, now healed"
    return bool(GONE.match(re.split(r"[,;]|\b(?:and|but|with|no|or)\b", text[b:], maxsplit=1, flags=I)[0]))


def _said(rx: re.Pattern, text: str, plainly: bool = True) -> list[re.Match]:
    """Where the text says that it is there; plainly: now, and without a doubt (the dictation, not the note: "s/p" is ordinary there)."""
    out = []
    for m in rx.finditer(text):
        s, e = next(((s, e) for s, e in sr.clauses(text) if s <= m.start() < e), (0, len(text)))
        if not _denied(text, m.start(), m.end()) and not (plainly and (sr.HIST.search(text[s:e]) or sr.HEDGE.search(text[s:e]))):
            out.append(m)
    return out


def _of_this_eye(quote: str, eye: str | None, rows) -> str:
    """The parts of a quote about this eye ("right 2+ NS, left 1+ NS"); a part that names no eye goes with the one before it.
    A part with only a grade is about the finding just named: "two plus nuclear sclerosis right eye, one plus on the left"."""
    if not eye or sr.sides(quote) != {"OD", "OS"}:
        return quote
    keep, now, last = [], set(), []
    for s, e in sr.clauses(quote):
        part = quote[s:e]
        now = sr.sides(part) or now
        named = list(dict.fromkeys(m[0] for _, said, _ in rows for m in _said(said, part)))
        if not now or eye in now:
            keep.append(f"{part} {last[0]}" if len(last) == 1 and not named and len(GRADE.findall(part)) == 1 else part)
        last = named or last
    return " , ".join(keep)


APART = re.compile(r"[,;.]|\b(?:and|with|or|but)\b", I)
JOINED = re.compile(r"\W*(?:(?:and|with|or|sclerotic)\W*)?", I)


def _grades(text: str, rows, dictated: bool = True) -> dict[str, set[str]]:
    """{finding: its grades}: the grade right before it ("1+ cell"), else the one after it ("cell 1+", "cell was 2+, now 1+": both,
    either one in the note is a dictated one). In the note a finding without its own grade takes its neighbour's ("1+ cell and flare"):
    that is only a doubt in the dictation, so nothing is asked about it there."""
    earlier = [(s, e) for s, e in sr.clauses(text) if EARLIER.search(text[s:e])] if dictated else []
    marks: list[tuple[int, int, list, str]] = [(m.start(), m.end(), [], m[0].lower()) for m in GRADE.finditer(text) if not any(s <= m.start() < e for s, e in earlier)]
    for a, b, n in sorted((m.start(), m.end(), n) for n, said, held in rows for m in _said(said if dictated else held, text, dictated)):
        if (old := next((k for k, (s, e, names, _) in enumerate(marks) if names and s <= a < e), None)) is not None:
            marks[old] = (marks[old][0], max(b, marks[old][1]), [*marks[old][2], n], "")       # one word, two names for it: "nuclear"
        else:
            marks.append((a, b, [n], ""))
    marks.sort(key=lambda m: m[0])
    own: list[set] = [set() for _ in marks]
    gap = lambda k: text[marks[k][1]:marks[k + 1][0]]       # noqa: E731
    for k, (_, _, names, g) in enumerate(marks):
        if not g:
            continue
        before = next((n for n in range(k - 1, -1, -1) if marks[n][2]), None)
        follows = k + 1 < len(marks) and marks[k + 1][2] and not APART.search(gap(k))
        if before == k - 1 and before is not None and not own[before] and not APART.search(gap(before)) or \
                not follows and before is not None and not re.search(r"\b(?:and|with|or)\b", text[marks[before][1]:marks[k][0]], I):
            own[before].add(g)                                  # "cell 1+, flare 2+"; "cell was 2+, now 1+"
        elif follows:
            own[k + 1].add(g)
        elif later := next((n for n in range(k + 1, len(marks)) if marks[n][2]), None):
            if marks[later - 1][3] and later - 1 > k:
                own[later].add(g)                               # "from 2+ to 1+ cell"
    terms = [k for k, m in enumerate(marks) if m[2]]
    if not dictated:
        for order in (terms, terms[::-1]):
            for a, b in zip(order, order[1:]):
                if own[a] and not own[b] and abs(a - b) == 1 and JOINED.fullmatch(gap(min(a, b))):
                    own[b] = own[a]
    out: dict[str, set[str]] = {}
    for k in terms:
        for n in marks[k][2] if own[k] else []:
            out.setdefault(n, set()).update(own[k])
    return out


def _problems(field: str, value: str, quotes: list[str], elsewhere: str, sentences: list[str]) -> list[str]:
    fam, eye = sr.family(field), sr.eye_of(field)
    rows, out = FINDINGS.get(fam, []), []
    text = " , ".join(_of_this_eye(_today(_plain(q[:1000])), eye, rows) for q in quotes if not sr.CORRECTION.search(q))[:2000]
    if fam in CHAMBERS:      # "AC 2+ cell, vitreous clear": both have cells, a part that names only the other one is not about this one
        own, other = CHAMBERS[fam]
        text = " , ".join(text[s:e] for s, e in sr.clauses(text) if own.search(text[s:e]) or not other.search(text[s:e]))
    val, elsewhere = _plain(value[:1000]), elsewhere[:3000]
    if not text.strip(" ,"):
        return out
    # 1. an abnormal finding that was said and is nowhere in this eye's exam
    normal = agreement.is_normal(value, fam) or fam in ("pupils", "visual_fields") and re.search(r"\b(?:reactive|perrla|full|normal)\b", value, I)
    owned = [(n, rx, rx) for n, rx in coverage.LESION_RX] if normal else []
    lost = [n for n, said, held in rows + owned if _said(said, text) and not _said(held, val, False) and not (n in MOVES and _said(said, elsewhere, False))]
    if lost:
        out.append("leaves out " + " and ".join(f"\"{n}\"" for n in lost))
    # 2. the grade of a finding that both of them name
    graded = [*rows, EDEMA] if fam in ("cornea", "macula", "optic_nerve") else rows
    said_g, filed_g = _grades(text, graded), _grades(val, graded, False)
    for n, _, held in graded:
        if n in said_g and n not in lost and _said(held, val, False) and not said_g[n] & filed_g.get(n, set()):
            if n in ("cataract", "dense cataract") and said_g[n] & set().union(*filed_g.values()):
                continue                                              # "2+ cataract" filed as "2+ NS": the same finding, another name
            out.append(f"has {n} {' and '.join(sorted(filed_g[n])) if n in filed_g else 'without its grade'}, dictated {' and '.join(sorted(said_g[n]))}")
    if fam == "optic_nerve" and (cup := [float(x) for x in CUP.findall(RIM.sub(" ", text))]):
        has = [float(x) for x in CUP.findall(RIM.sub(" ", val))]
        if not sr.numbers(val):
            out.append(f"leaves out the cup to disc ratio ({cup[0]:g})")
        elif has and not set(has) & set(cup):
            out.append(f"has a cup to disc ratio of {has[0]:g}, dictated {cup[0]:g}")
    # 3. words its own sentences say of the other eye
    from . import said_findings                                      # here, not at the top: it reads this module's word lists
    if not out and (foreign := said_findings.of_other_eye(field, value, [s for s in sentences if not sr.CORRECTION.search(s)])):
        out.append("holds what was said of the other eye: " + " and ".join(f"\"{v}\"" for v in foreign))
    # 4. a place that excludes the dictated one
    for group in GROUPS:
        said, filed = ({n for n, rx in group.items() if rx.search(t)} for t in (text, val))
        if said and filed - said:
            out.append(f"says {' and '.join(sorted(filed - said))}, dictated {' and '.join(sorted(said))}")
    return out


def differences(draft: dict, evidence, transcript: str, final: dict | None = None) -> list[sr.Item]:
    """One question per finding of the draft that lost or swapped something. final: the note as submitted. A finding the draft
    was asked about is judged again on the submitted value, so correcting it answers the question."""
    quotes: dict[str, list[str]] = {}
    said = [" ".join(transcript[s:e].split())[:1000] for s, e in sr.sentences(transcript)]
    for e in evidence:
        if sr.locate(transcript, e.quote):
            quotes.setdefault(e.field, []).append(e.quote)

    around = {k: list(dict.fromkeys([s for s in said if any(" ".join(q.split())[:200].rstrip(" .;") in s for q in v)] or v)) for k, v in quotes.items()}

    def judge(field, note):
        eye = sr.eye_of(field)
        rest = " , ".join(_plain(str(v)) for k, v in note.items() if v and k != field and sr.eye_of(k) == eye and any({sr.family(k), sr.family(field)} <= g for g in TOGETHER))
        return _problems(field, str(note[field]), quotes[field], rest, around[field]) if note.get(field) else []

    out = []
    for field in draft:
        if field in ("assessment_text", "plan_text") or field not in quotes:
            continue
        note = draft
        found = judge(field, draft)
        if found and final is not None:
            note, found = final, judge(field, final)
        if found:
            words = " … ".join(dict.fromkeys(" ".join(q.split()) for q in quotes[field]))
            out.append(("contradiction", field, f"{field}: \"{note[field]}\" {'; '.join(found)}. Dictated: \"{words}\""))
    return out
