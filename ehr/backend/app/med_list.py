"""The patient's medication list, kept right by a signed visit.

Words cannot prove that two lines are one drug, or that an instruction to stop stood. So signing does by itself only what is certain:
changes(): a prescription that says exactly what a line says changes nothing (and the dialog says so); a new frequency for the ONE line of the
same product and eye replaces it (the old line stays as history); every other prescription is added as signed.
questions(): older lines a new prescription may replace (another brand, form or strength, one eye of two, a combination), and lines the plan
may stop. unclear(): words that stop something no line could be found for ("stop the antibiotic drop"). The physician answers in the signing
dialog (POST /encounters/{id}/medication-list); what nobody answered becomes a task.
Pure functions, used by the preview and by /sign alike, so the dialog shows exactly what signing does.
"""
import re
from functools import lru_cache

from psycopg.types.json import Jsonb

from . import cds
from . import scribe_review as sr

# Words that do not make it another product: salts and plain words for an eye drop.
_FILLER = {"ophthalmic", "ophth", "solution", "suspension", "soln", "susp", "drop", "drops", "eye", "eyedrops", "gtt", "gtts", "generic", "maleate", "acetate",
           "hydrochloride", "hcl", "tartrate", "sodium", "etabonate", "tromethamine", "and", "the", "mg", "mcg", "ml", "percent", "unit", "units"}
# Words for a form: another product, but the same drug.
_FORM = {"ointment", "oint", "gel", "xe", "er", "xr", "sr", "la", "tablet", "tablets", "tab", "tabs", "capsule", "capsules", "cap", "caps", "pill", "pills", "oral", "po", "cream",
         "inhaler", "spray", "injection", "pf", "p", "preservative", "free", "forte", "mild", "emulsion", "liquid", "extended", "release", "sm", "ls", "z", "day"}
# Brand and generic are the same product in one strength: one may stand for the other without a question. cds.BRANDS is wider (made for allergies:
# Vyzulta contains latanoprost and is not latanoprost; Timoptic and Pred Forte say nothing, or something else, about the strength on the list).
_SAME_PRODUCT = {"trusopt", "azopt", "cosopt", "simbrinza", "combigan", "vigamox", "ocuflox", "besivance", "xalatan", "rhopressa", "durezol", "tobradex", "polytrim", "rocklatan", "maxitrol",
                 "zylet", "xiidra"}
_RELATED = {**cds.BRANDS, "pred mild": "prednisolone", "omnipred": "prednisolone", "iyuzeh": "latanoprost", "xelpros": "latanoprost", "zioptan": "tafluprost", "alrex": "loteprednol",
            "inveltys": "loteprednol", "eysuvis": "loteprednol", "fml": "fluorometholone", "flarex": "fluorometholone", "maxidex": "dexamethasone", "tobrex": "tobramycin",
            "acular": "ketorolac", "acuvail": "ketorolac", "prolensa": "bromfenac", "bromday": "bromfenac", "ilevro": "nepafenac", "nevanac": "nepafenac",
            "pataday": "olopatadine", "patanol": "olopatadine", "pazeo": "olopatadine", "zaditor": "ketotifen", "alaway": "ketotifen", "lastacaft": "alcaftadine", "eylea": "aflibercept",
            "lucentis": "ranibizumab", "avastin": "bevacizumab", "vabysmo": "faricimab", "valtrex": "valacyclovir", "zovirax": "acyclovir", "zirgan": "ganciclovir", "viroptic": "trifluridine"}
_VAGUE = {"as", "directed", "stated", "continue", "continued", "continuing", "unchanged", "same", "current", "change", "prescribed", "directions", "dose", "regimen", "at", "drop", "drops", "in",
          "to", "the", "each", "eye", "eyes", "instill", "use", "take", "and", "of", "a"}
_EYES = {"od": "OD", "right": "OD", "os": "OS", "left": "OS", "ou": "OU", "both": "OU"}


def _words(name: str, brands: dict) -> frozenset:
    n = " ".join(re.findall(r"[a-z0-9.']+", name.lower()))
    for brand in sorted(brands, key=len, reverse=True):
        n = re.sub(rf"\b{re.escape(brand)}\b", brands[brand], n)
    return frozenset(w for w in re.findall(r"[a-z0-9']+", re.sub(r"\b\d+(?:\.\d+)?(?:mg|mcg|ml)?\b|(?<!\w)\.\d+", " ", n)) if w not in _FILLER)


@lru_cache(4096)
def product(name: str) -> frozenset:
    """Drug and form, whatever it is called: "Xalatan", "latanoprost 0.005%" and "Latanoprost drops" are one; an ointment is another."""
    return _words(name, {b: g for b, g in cds.BRANDS.items() if b in _SAME_PRODUCT}) or frozenset([name.lower().strip()])


@lru_cache(4096)
def drugs(name: str) -> frozenset:
    """What it contains, forms left out: enough to ask about, never enough to act on."""
    return _words(name, _RELATED) - _FORM or frozenset([name.lower().strip()])


def _numbers(text: str | None) -> set[float]:
    return {float(x) for x in re.findall(r"(?<![\w.])(?:\d+(?:\.\d+)?|\.\d+)(?=\s*%|\s*[a-z]|\W|$)", (text or "").lower())}


def _directions(sig: str | None, eye: str = "NA") -> tuple:
    """What the directions say, in order ("qid for 1 week, then bid" is not "bid for 1 week, then qid"). An eye other than the line's own counts."""
    out, at, s = [], 0, re.sub(r"\bnot stated\b|\bno changes?\b|\bas before\b", " ", (sig or "").lower())
    s = re.sub(r"\b(?:a|per|each|in the) day\b", "daily", s)        # "one drop a day" is a frequency
    def words(text):
        for w in re.findall(r"[a-z0-9.]*[a-z0-9]", text):
            w = _EYES.get(w, w)
            if w != eye and w not in _VAGUE and not (w == "OU" and eye == "OU"):
                out.append(w)
    for m in sr.FREQ.finditer(s):
        words(s[at:m.start()])
        out.extend(sorted(sr.sig_tokens(m.group())))
        at = m.end()
    words(s[at:])
    return tuple(x for x in out if x != "1drop") if len([x for x in out if x.endswith("drop")]) == 1 else tuple(out)


def _frequency(d: tuple) -> bool:
    return any(re.fullmatch(r"f\d|hs|prn|q\w+h", x) for x in d)


def _get(m, k):
    return m.get(k) if isinstance(m, dict) else getattr(m, k)


def _kind(m) -> str | None:
    """"eye" or "body" (a tablet, an inhaler): cyclosporine 100 mg is not Restasis."""
    text = f"{_get(m, 'name')} {_get(m, 'sig') or ''}".lower()
    if _get(m, "eye") != "NA":
        return "eye"
    if re.search(r"(?:\b|\d)(?:mg(?!\s*/\s*ml)|mcg)\b|\b(?:oral\w*|po|by mouth|tab(?:let)?s?|cap(?:sule)?s?|pills?|inhaler|puffs?|injection)\b", text):
        return "body"
    return "eye" if re.search(r"%|\b(?:drops?|gtts?|ophth\w*|eye\w*)\b", text) else None


def _elsewhere(a, b) -> bool:
    return None not in (_kind(a), _kind(b)) and _kind(a) != _kind(b)


def _nothing_new(row, m) -> bool:
    """The prescription says nothing the line does not say (its eye is compared by the caller)."""
    old, new = (_directions(_get(x, "sig"), _get(x, "eye")) for x in (row, m))
    if product(_get(row, "name")) != product(_get(m, "name")) or _elsewhere(row, m) or not _numbers(_get(m, "name")) <= _numbers(_get(row, "name")):
        return False
    if _kind(row) == "body" and _kind(m) is None:
        return False                                             # a tablet on the list, a drop without its eye in the note?
    return not new or old == new                                 # not new: "continue latanoprost"


def label(m) -> str:
    return " ".join(x for x in (_get(m, "name"), _get(m, "eye"), _get(m, "sig")) if x and x != "NA")


def _line(m, row=None) -> dict:
    """The line as signed. Only a strength the note leaves out altogether is taken from the line it replaces."""
    keep = row and not _numbers(m.name) and not any(re.search(r"\d", w) for w in re.findall(r"\S+", sr.FREQ.sub(" ", m.sig or "")))
    return {"name": row["name"] if keep else m.name, "eye": m.eye, "sig": m.sig}


def _strength_only(a: str, b: str) -> bool:
    """The numbers in two names are the same, left out, or two strengths with a unit ("vitamin B 12" and "vitamin B 6" are not)."""
    x, y = _numbers(a), _numbers(b)
    return x == y or not x or not y or len(sr.concentrations(a)) == len(x) and len(sr.concentrations(b)) == len(y)


def _same_eye(a: str, b: str) -> bool:
    return {a, b} != {"OD", "OS"}


def changes(active: list[dict], meds: list, text: str | None = None) -> list[dict]:
    """What signing does with these prescriptions, in order: [{"line": the new line, "old": the line it replaces or None}].
    A prescription that continues a line as it is, is not in it. See continued(). text: the plan; a line it may stop is asked about, not replaced."""
    kept, out, stopped = continued(active, meds), [], {q["row"]["med_id"] for q in stops(active, text)}
    for i, m in enumerate(meds):
        if i in kept or any(c["line"]["eye"] == m.eye and product(c["line"]["name"]) == product(m.name) and _numbers(c["line"]["name"]) == _numbers(m.name)
                            and _directions(c["line"]["sig"]) == _directions(m.sig) for c in out):
            continue                                             # as before, or the same prescription twice in one note
        rows = [r for r in active if drugs(r["name"]) & drugs(m.name)]
        alone = len(rows) == 1 and sum(bool(drugs(x.name) & drugs(m.name)) for x in meds if not getattr(x, "refill", False)) == 1   # a taper, two strengths, a combination: asked. A refill beside it is no second prescription: /sign refuses the two together
        sure = alone and rows[0]["eye"] == m.eye and product(rows[0]["name"]) == product(m.name) and _kind(rows[0]) == _kind(m) and rows[0]["med_id"] not in stopped \
            and _frequency(_directions(m.sig, m.eye)) and _strength_only(rows[0]["name"], m.name)
        out.append({"line": _line(m, rows[0] if sure else None), "old": rows[0] if sure else None})
    return out


def continued(active: list[dict], meds: list) -> dict[int, list[dict]]:
    """Prescriptions (by position) that say nothing new, with the lines they continue."""
    out = {}
    for i, m in enumerate(meds):
        same = [r for r in active if _nothing_new(r, m)]
        by_eye = {r["eye"]: r for r in same}
        related = [r for r in active if drugs(r["name"]) & drugs(m.name)]
        if m.eye in by_eye:
            out[i] = [by_eye[m.eye]]
        elif m.eye == "NA" and len(same) == 1 == len(related):
            out[i] = same                                        # the note names no eye, the list does
        elif m.eye == "OU" and {"OD", "OS"} <= set(by_eye):
            out[i] = [by_eye["OD"], by_eye["OS"]]
        elif m.eye in ("OD", "OS") and "OU" in by_eye and any({x.eye, m.eye} == {"OD", "OS"} and _nothing_new(by_eye["OU"], x) for x in meds):
            out[i] = [by_eye["OU"]]                              # both eyes, written as two lines
    return out


_FIRM = r"(?:stop(?:s|ped|ping)?|discontinu\w*|d/?c(?:'?d)?|hold(?:ing)?(?: off(?: on)?)?|held|quit|cease\w*|cancel\w*|terminat\w*|paus\w+|suspend\w*|with(?:hold|held|draw|drawn)\w*)"
_STOP = rf"(?:{_FIRM}|remov\w+|(?:tak(?:e|ing)|leav(?:e|ing)) out|(?:take|leave)(?= (?:(?!out\b)[\w%/-]+(?:\.\d+%?)? ){{1,5}}out\b)|skip(?= (?:the|her|his)\b)|get rid of|dropping|not needed|avoid|taper\w* off|wean\w* off|off|no longer|no more|finish(?:ed)?|instead of|in place of|in lieu of|rather than|" \
        r"drop(?= (?:the|her|his)\b)|(?:(?<=^)|(?<=[,;.] )|(?<=and )|(?<=then ))drop(?= [a-z]{4}))"
_KEEP = r"(?:continu\w*|keep\w*|start\w*|begin\w*|add(?:ed|ing)?|resum\w*|restart\w*|maintain\w*|refill\w*|renew\w*|stay\w*|remain\w*|increas\w*|decreas\w*|reduc\w*)"
_SWAP = r"(?:switch\w*|chang\w*|replac\w*|swap\w*|substitut\w*|transition\w*|convert\w*|exchang\w*|trad(?:e|ed|ing)|mov(?:e|ed|ing)|cut)"
_VERB = re.compile(rf"\b(?:(?P<stop>{_STOP})|(?P<keep>{_KEEP})|(?P<swap>{_SWAP}))(?!\w)", re.I)
_NEVER = re.compile(rf"\b(?:don'?t|do not|never|not to|not|cannot|can'?t|no need to|should not|without)\s+(?:(?:to|yet|just|abruptly|suddenly|ever)\s+)*{_STOP}(?!\w)", re.I)
# "do not continue timolol", "does not need timolol", "but not timolol": a stop
_NOT_ON = re.compile(rf"\b(?:(?:don'?t|do not|does not|doesn'?t|did not|not to|will not|won'?t|never|should not|must not|no need to)\s+(?:{_KEEP}|use|take|need|require)|(?:but|and|,) not)(?!\w)", re.I)
_ALONE = re.compile(r"\s*(?:$|[,:.)(-]|(?:it|this|that|them|these|both|now|today|after|on|in|until|if|for|because|by|at|when|as|due|and|or|since|last|yesterday|tomorrow|immediately|altogether|"
                    r"completely|then|needed|required|necessary|tolerated|working)\b)", re.I)
_IT = re.compile(rf"\b{_FIRM}\s*(?:$|[,:]|(?:it|this|that|them|these|both(?! eyes?)|now|today|tomorrow|immediately|and|for now|the (?:drop|med\w*|drug))\b)", re.I)
_ALL = re.compile(r"\s*(?:(?:the|her|his|their|both|these|those|using|taking)\s+)*(?:drops|medications?|meds|drugs)\b|[^,;]*?\b(?:(?:all|every|both)(?:\s+[\w-]+){0,3}?\s+(?:drops?|medications?|meds|drugs?)\b"
                  r"|everything|all\s*(?:$|(?=\b(?:but|except|other than|apart from)\b)))", re.I)
# Kinds of drug a line is not called by. And what is stopped every day and is no drug: a whitelist, it silences a question.
_DRUG_WORDS = {w for x in _RELATED.items() for w in " ".join(x).split() if len(w) > 3} - _FORM
_CLASS = re.compile(r"\b(?:antibiotics?|steroids?|(?:beta|alpha)[ -]?\w*|prostaglandins?|nsaids?|antivirals?|post-?op\w*|lubricants?|tears|glaucoma|other|others|ointment)\b", re.I)
_NO_DRUG = re.compile(r"\s*(?:(?:the|her|his|all|any|wearing|using|with|off|on|of)\s+)*(?:smok\w+|tobacco|vaping|alcohol|contacts?(?! dermatitis)|(?:soft |rigid )?(?:contact )?lens(?:es)?|cl\b|(?:eye )?rubbing|"
                      r"(?:the )?(?:patch\w*|shield|tape)|work|driving|make-?up|mascara|exercise|swimming|surgery|laser|injections?|testing|glasses|progressives?)\b", re.I)
_EXCEPT = re.compile(r"\b(?:except|but|other than|apart from|besides|aside from)\b", re.I)
_TO = re.compile(r"\b(?:to|with|for|by|over)\b", re.I)
_SENTENCE = re.compile(r"[;\n]|\.(?!\d)")


_TO_DO = re.compile(r"re\w+|obs\w*|monitor\w*|follow\w*|rtc|call\w*|see|check\w*|use|warm|consider\w*|order\w*|schedul\w*|discuss\w*|oct|hvf|glasses|photos?|labs?|tears", re.I)


def _pattern(names) -> re.Pattern:
    return re.compile(r"(?<![\w/-])(?:" + "|".join(r"[\s/-]+(?:and\s+)?".join(map(re.escape, n.split())) for n in sorted(names, key=len, reverse=True) if n) +
                      r")(?!\w|[/-](?!(?:maleate|acetate|hcl|xe|pf)\b)[a-z])", re.I)


@lru_cache(4096)
def _spoken(name: str) -> tuple[re.Pattern, re.Pattern]:
    """(the ways this line is called, any single word of it)."""
    has, plain = drugs(name), " ".join(w for w in re.findall(r"[a-z']+", name.lower()) if w not in _FILLER | _FORM)
    names = {plain or name.lower(), *(b for b in _RELATED if drugs(b) == has), *(g for g in _RELATED.values() if frozenset(g.split()) == has), *(has if len(has) == 1 else ())}
    return _pattern(names), _pattern({w for w in has | set(plain.split()) if len(w) > 3} or names)


def _new_drug(after: str) -> bool:
    """"to Cosopt" names something; "to twice a day", "to 0.5%" are directions."""
    return any(re.search("[a-z]{3}", w) for w in _directions(sr.CONC.sub(" ", after)) if not re.fullmatch(r"f\d|q\w+h|prn|for\w+|\w+drop", w))


def _looks_back(s: str, end: int, verb) -> bool:
    """Is a stop verb about the drug that ends at `end`, before it: "timolol: stop", "timolol was discontinued given her asthma"?"""
    return bool(_ALONE.match(s[verb.end():]) or re.search(r"(?:ed|held|no longer|d/?c'?d)$", verb.group(), re.I) and re.fullmatch(r"\W*(?:\w+\W+){0,3}", s[end:verb.start()] + " "))


def _stopped(s: str, start: int, end: int) -> bool:
    """Does this sentence stop, or swap away, the drug named at start:end? The verb nearest before it decides, else the one after it."""
    verb = ([v for v in _VERB.finditer(s) if v.end() <= start] or [None])[-1]
    nxt = _VERB.search(s, end)
    rest = s[end:]
    if verb and verb["stop"]:
        return True
    if verb and verb["swap"]:
        between, to = s[verb.end():start], _TO.search(rest)
        if re.search(r"\bfor\b|\bfrom\s+$", between) or not _TO.search(between) and (not to or _new_drug(rest[to.end():])):
            return True
    if nxt and nxt["stop"]:                                      # "timolol was discontinued given her asthma"; "timolol, stop the ointment" is unclear()'s
        return _looks_back(s, end, nxt)
    return bool(nxt and nxt["swap"] and (to := _TO.search(s, nxt.end())) and _new_drug(s[to.end():]))


def _sentences(text: str | None) -> tuple[list[str], list[str]]:
    """The plan sentence by sentence: as read (a negated stop is a "continue"), and as written."""
    # "Stop the following:" and its lines are one instruction
    text = re.sub(rf"(\b{_FIRM}\b[^.;\n]*:)[ \t]*\n+((?:[^\n]+\n?)+)", lambda m: m[1] + " " + ", ".join(x.strip(" -*\u2022") for x in m[2].splitlines()) + "\n", re.sub(r"\s*(?:->|\u2192)\s*", " switched to ", text or ""), flags=re.I)
    return [_NOT_ON.sub(" off ", _NEVER.sub(" continue ", x)) for x in _SENTENCE.split(text) if x.strip()], [" ".join(x.split()) for x in _SENTENCE.split(text) if x.strip()]


def _unknown_beside(s: str, start: int, end: int, named: list) -> bool:
    """"Stop moxi and ketorolac": a word in the enumeration that no line is called by."""
    first = min(named)[0]
    if (colon := s.find(":", start, first)) >= 0:                # "stop the following: ..."
        start = colon + 1
    at = start
    for part in [*re.split(r"(\s*(?:,|&|\+|/|\band\b|\bplus\b|\bthen\b)\s*)", re.split(r"[(:]|\b(?:because|due|for|until|if|when|since|given|as|after|before|at|to|with|from|by|but)\b", s[start:end])[0])]:
        words = [w for w in re.findall(r"[a-z]{3,}", part.lower()) if w not in _FILLER | _FORM | _VAGUE | _EYES.keys() | {"both", "her", "his", "their", "all", "now", "today", "also", "using", "taking", "then", "following"}]
        if words and not any(at <= a < at + len(part) for a, _ in named) and (at < first or len(words) == 1 and not _TO_DO.match(words[0])):
            return True
        at += len(part)
    return False


def _read(active: list[dict], text: str | None) -> tuple[list[dict], list[str]]:
    """(lines the plan may stop: [{"row", "quote"}], sentences that stop something no line was found for). Asks too often rather than too seldom."""
    out, lost, before = [], [], ("", set())
    rows = [(r, *_spoken(r["name"])) for r in active]
    for s, sentence in zip(*_sentences(text)):
        spans = {r["med_id"]: [m.span() for m in rx.finditer(s)] for r, rx, _ in rows}
        taken = [x for v in spans.values() for x in v]
        for r, _, word in rows:                                  # "stop tears", "stop timolol" when only the combination is on the list
            spans[r["med_id"]] = spans[r["med_id"]] or [m.span() for m in word.finditer(s) if not any(a <= m.start() and m.end() <= b for a, b in taken)]
        hit, quote, every = {k for k, v in spans.items() if any(_stopped(s, *x) for x in v)}, sentence, False
        verbs, switched = [*_VERB.finditer(s)], set()
        for v, nxt in zip(verbs, [*verbs[1:], None]):
            if v["swap"] and not hit and (to := _TO.match(s, v.end() + 1)) and not _NO_DRUG.match(s, to.end()) and (   # "IOP high on Lumigan. Switch to Rocklatan."
                    set(re.findall(r"[a-z]+", s[to.end():].lower())) & _DRUG_WORDS or re.match("switch|swap|transition|convert", v.group(), re.I) and _new_drug(s[to.end():])):
                switched, quote = before[1] - {k for k, w in spans.items() if w}, f"{before[0]}. {sentence}".lstrip(". ")
                if not switched:
                    lost.append(sentence[:300])
            if not v["stop"]:
                continue
            what = s[v.end():nxt.start() if nxt else len(s)]     # what this verb is about
            if _ALL.match(what):
                but = _EXCEPT.search(s, v.end())
                spared = {k for k, w in spans.items() if but and any(x[0] > but.start() and not re.search(rf"\b{_FIRM}\b", s[but.end():x[0]], re.I) for x in w)}
                every, hit = True, (hit | spans.keys()) - spared
                continue
            named = [x for w in spans.values() for x in w if v.end() <= x[0] < v.end() + len(what)]
            plain = "".join(c for i, c in enumerate(what, v.end()) if not any(a <= i < b for a, b in named))
            if not re.fullmatch(_FIRM, v.group(), re.I) or _NO_DRUG.match(what):
                continue
            said = any(b <= v.start() and not any(b <= x.start() < v.start() for x in verbs) and _looks_back(s, b, v) for k in hit for _, b in spans[k])   # "timolol: stop"
            it = _IT.match(s, v.start())
            if not hit and before[1] and it:   # "Not controlled on timolol. Stop it."
                hit, quote = before[1], f"{before[0]}. {sentence}"
            elif _CLASS.search(plain) or not named and not said and not (it and hit) or named and _unknown_beside(s, v.end(), v.end() + len(what), named):
                lost.append(sentence[:300])
        hit = hit | switched
        if any(spans.values()):
            before = (sentence, {k for k, v in spans.items() if v})
        eyes = sr.sides(s)
        for r, *_ in rows:
            if r["med_id"] not in hit or any(q["row"] is r for q in out):
                continue
            if len(eyes) == 1 and r["eye"] in ("OD", "OS") and r["eye"] not in eyes and not _EXCEPT.search(s) and (
                    every or any(x["med_id"] in hit and x is not r and drugs(x["name"]) == drugs(r["name"]) for x in active)):
                continue                                         # the other eye's line of the same drug is the one meant
            out.append({"row": r, "quote": quote[:300]})
    return out, list(dict.fromkeys(lost)) if active else []


def same(active: list[dict], meds: list) -> list[dict]:
    return list({r["med_id"]: r for rows in continued(active, meds).values() for r in rows}.values())


def stops(active: list[dict], text: str | None) -> list[dict]:
    return _read(active, text)[0]


def unclear(active: list[dict], text: str | None) -> list[str]:
    return _read(active, text)[1]


def questions(active: list[dict], changed: list[dict], text: str | None, meds: list) -> list[dict]:
    """What the physician is asked about the list before signing: {"row", "why"}, and "ask" where the signing window needs fewer words than a task (the new directions stand there already). The answer: it stays, or it (or one of its eyes) is stopped."""
    gone = {c["old"]["med_id"] for c in changed if c["old"]}
    out = {q["row"]["med_id"]: {"row": q["row"], "why": f"The plan: \u201c{q['quote']}\u201d"} for q in stops(active, text) if q["row"]["med_id"] not in gone}
    kept = {r["med_id"] for r in same(active, [m for m in meds if not getattr(m, "refill", False)])}      # refilled, and prescribed in other words as well: asked
    for r in active:
        by = [c["line"] for c in changed if not c["old"] and drugs(r["name"]) & drugs(c["line"]["name"]) and _same_eye(r["eye"], c["line"]["eye"]) and not _elsewhere(r, c["line"])]
        if by and r["med_id"] not in gone | kept | out.keys():
            out[r["med_id"]] = {"row": r, "why": f"Newly prescribed: {'; '.join(map(label, by))}. Does it replace this one?",
                                "ask": f"Does the new {' or '.join(dict.fromkeys(label({'name': x['name'], 'eye': x['eye']}) for x in by))} replace it?"}
    return list(out.values())


def rx_title(line, failed=False) -> str:
    return ("Prescription not sent electronically: " + ("(sending failed) " if failed else "") + label(line))[:300]


def _insert(conn, pid, eid, line, erx_status, source):
    return conn.execute("INSERT INTO medications (clinic_id, patient_id, encounter_id, name, eye, sig, erx_status, source) "
                        "VALUES (current_clinic(), %s, %s, %s, %s, %s, %s, %s) RETURNING *",
                        (pid, eid, line["name"], line["eye"], line["sig"], erx_status, source)).fetchone()


def refill_title(line) -> str:
    return rx_title(line).replace("Prescription", "Refill", 1)


def refilled(t: dict) -> str:
    """The line of the list that this task refills."""
    return t["title"].split(": ", 1)[1]


AT_PHARMACY = "is at the pharmacy, but from now on it is only for: "      # called in for both eyes, and one eye was stopped since: the bottle comes
CHANGED = "the medicine was changed. Instead comes: "
STOPPED = "the medicine was stopped"


def refill_news(conn, user, pid):
    """What the patient has to hear about refills by phone, as ONE task of the front desk. It is worked out anew from the refills themselves whenever one is ordered or ends, never written into an
    older task: a refill that comes and that they were not told of; one that does not come (or is different now) and that they were told of, or were about to be. An outdated task is closed, so nobody
    can close its old words as told. Two weeks after it was called in the drops have been fetched. What the pharmacy has to hear is worked out in the same way."""
    _pharmacy(conn, user, pid)
    open_ = conn.execute("SELECT task_id, news, title, detail FROM tasks WHERE patient_id = %s AND news IS NOT NULL AND status = 'open' FOR UPDATE", (pid,)).fetchall()
    heard, about = {}, {k for t in open_ for k in t["news"]}
    rx = conn.execute("SELECT task_id, call_id, title, status, refill_off, created_at, to_char(created_at, 'FMMon FMDD') AS day FROM tasks WHERE patient_id = %s AND kind = 'rx' AND refill_of IS NOT NULL AND starts_with(title, 'Refill') "
                      "AND (coalesce(done_at, now()) > now() - interval '14 days' OR task_id::text = ANY(%s)) ORDER BY created_at, title", (pid, list(about))).fetchall()      # what nobody has said yet never gets too old
    for t in conn.execute("SELECT news FROM tasks WHERE status = 'done' AND jsonb_exists_any(news, %s) ORDER BY done_at", ([str(t["task_id"]) for t in rx],)).fetchall():
        heard.update(t["news"])
    for t in rx:
        t["line"], t["now"], t["heard"] = refilled(t), True if t["status"] != "cancelled" and t["refill_off"] is None else t["refill_off"] or "it could not be ordered", heard.get(str(t["task_id"]), None if t["call_id"] else True)      # ordered at a visit: the patient was in the room
    here = [t for t in rx if t["now"] is True]
    comes = [t for t in here if t["heard"] is not True]
    off = [t for t in rx if t["now"] is not True and (t["heard"] is not None and t["heard"] != t["now"] or t["heard"] is None and str(t["task_id"]) in about)
           and not any(n["line"] == t["line"] and n["created_at"] > t["created_at"] for n in here)      # ordered again since: that is the news
           and not (t["heard"] is None and any(n["line"] == t["line"] for n in comes))]      # the same line comes, and of this second bottle they never heard
    lines, no, changed, another = [f"Refill ordered: {t['line']}" for t in comes], False, False, bool(comes)
    for t in off:
        stands = next((n for n in here if n["line"] == t["line"]), None)      # an earlier bottle of the same line
        other = t["now"].startswith((AT_PHARMACY, CHANGED))
        no, changed, another = no or not other, changed or other, another or bool(stands)
        lines.append(f"The refill of {t['line']} {t['now']}." if t["now"].startswith(AT_PHARMACY) else
                     f"The refill of {t['line']}{f' ordered on {t['day']}' if stands else ''} does not come: {t['now']}." + (f" An earlier one, ordered on {stands['day']}, stands." if stands else "")
                     + (" The patient was told that it is ordered." if t["heard"] is True else ""))
    news = {str(t["task_id"]): t["now"] for t in [*comes, *off]}
    title = "Tell the patient: " + ("one refill does not come" if no and (another or changed) else "the refill does not come" if no else "the prescription has changed" if changed else "the refill is ordered")
    detail = "\n".join(dict.fromkeys(lines))
    if len(open_) < 2 and (not news and not open_ or open_ and (open_[0]["news"], open_[0]["title"], (open_[0]["detail"] or "").split("\nNumber: ")[0]) == (news, title, detail)):
        return
    conn.execute("UPDATE tasks SET status = 'cancelled', done_at = now(), done_by = %s, resolution = 'the refills have changed' WHERE task_id = ANY(%s)", (user["sub"], [t["task_id"] for t in open_]))
    if not news:
        return
    call = max([*comes, *off], key=lambda t: t["created_at"])["call_id"]
    conn.execute("INSERT INTO tasks (clinic_id, patient_id, kind, title, role, due_on, urgent, detail, call_id, news) SELECT current_clinic(), %(p)s, 'call', %(t)s, 'frontdesk', current_date, %(u)s, "
                 "concat(%(d)s::text, E'\nNumber: ', coalesce(c.phone, p.phone, 'none on the chart')), %(c)s, %(n)s FROM patients p LEFT JOIN patient_calls c ON c.call_id = %(c)s WHERE p.patient_id = %(p)s",
                 {"p": pid, "t": title, "u": bool(off), "d": detail, "c": call, "n": Jsonb(news)})


NOT_WANTED = "Tell the pharmacy it is not wanted: "
_CLOSE = "\nClose with what the pharmacy said."
_same = lambda t: refilled(t)[:250]      # noqa: E731 - the line of a task; titles are cut at 300


def _pharmacy(conn, user, pid):
    """The technician's task about refills by phone that are, or may be, at the pharmacy and are not wanted: ONE per line, worked out anew from the refills, so it always names every bottle to cancel
    and every one that stands."""
    rx = conn.execute("SELECT *, to_char(created_at, 'FMMon FMDD, FMHH12:MI AM') AS day FROM tasks WHERE patient_id = %s AND kind = 'rx' AND refill_of IS NOT NULL AND starts_with(title, 'Refill') "
                      "AND (cancel_at_pharmacy OR status IN ('open', 'done') AND (refill_off IS NULL OR starts_with(refill_off, %s)) AND coalesce(done_at, now()) > now() - interval '90 days') ORDER BY created_at, title", (pid, AT_PHARMACY)).fetchall()
    open_ = conn.execute("SELECT * FROM tasks WHERE patient_id = %s AND kind = 'rx' AND status = 'open' AND starts_with(title, %s) ORDER BY created_at FOR UPDATE", (pid, NOT_WANTED)).fetchall()
    bad = {}
    for t in rx:
        if t["cancel_at_pharmacy"]:
            bad.setdefault(_same(t), []).append(t)
    for line in dict.fromkeys([*map(_same, open_), *bad]):
        had, text = [t for t in open_ if _same(t) == line], ""
        if line in bad:
            text = "\n".join(["Not wanted any more, cancel it at the pharmacy:", *(f"- ordered on {t['day']}, {f'closed as sent ({t['resolution']})' if t['status'] == 'done' else 'was on hold and may be there'}. Why: {t['refill_off']}." for t in bad[line]),
                              *(f"Still WANTED, do not cancel it: ordered on {t['day']}" + (f", but now only for {t['refill_off'].removeprefix(AT_PHARMACY)}" if t["refill_off"] else "") + "." for t in rx if not t["cancel_at_pharmacy"] and _same(t) == line)]) + _CLOSE
        if len(had) == 1 and text and had[0]["detail"].startswith(text):
            continue
        conn.execute("UPDATE tasks SET status = 'cancelled', done_at = now(), done_by = %s, resolution = 'the refills have changed' WHERE task_id = ANY(%s)", (user["sub"], [t["task_id"] for t in had]))
        if text:
            last, notes = bad[line][-1], "".join(t["detail"].partition(_CLOSE)[2] for t in had)      # what the technician wrote when they put it off
            conn.execute("INSERT INTO tasks (clinic_id, patient_id, kind, title, eye, role, detail, call_id, refill_of) VALUES (current_clinic(), %s, 'rx', %s, %s, 'technician', %s, %s, %s)",
                         (pid, (NOT_WANTED + refilled(last))[:300], last["eye"], text + notes, last["call_id"], last["refill_of"]))


def to_cancel(conn, pid, line: str) -> bool:
    """An earlier refill of this line is still to be cancelled at the pharmacy."""
    return any(_same(t) == line[:250] for t in conn.execute("SELECT title FROM tasks WHERE patient_id = %s AND cancel_at_pharmacy", (pid,)).fetchall())


def pharmacy_heard(conn, t: dict):
    """The technician closes that task (main.task_done): the pharmacy knows of every bottle it named."""
    if t["refill_of"] and t["title"].startswith(NOT_WANTED):
        ids = [x["task_id"] for x in conn.execute("SELECT task_id, title FROM tasks WHERE patient_id = %s AND cancel_at_pharmacy", (t["patient_id"],)).fetchall() if _same(x) == _same(t)]
        conn.execute("UPDATE tasks SET cancel_at_pharmacy = false WHERE task_id = ANY(%s)", (ids,))


def wanted_again(conn, was, now):
    """A line that was stopped for another person is back on the list (separate_charts.py): the bottles called in for it stand, unless the pharmacy has cancelled them already."""
    conn.execute("UPDATE tasks SET refill_of = %s, refill_off = NULL, cancel_at_pharmacy = false WHERE refill_of = %s AND status = 'done' AND (starts_with(refill_off, %s) OR cancel_at_pharmacy AND (refill_off = %s OR starts_with(refill_off, %s)))",
                 (now, was, AT_PHARMACY, STOPPED, CHANGED))


def refills_over(conn, user, tasks: list[dict], why: str, say: str):
    """Refills ordered on the phone (tasks of calls.py) that must not go out: off the technician's list, and the pharmacy hears of every one that may be there. say: why, for the front desk (no diseases)."""
    for t in tasks:
        if t["status"] == "open":
            conn.execute("UPDATE tasks SET status = 'cancelled', done_at = now(), done_by = %s, resolution = %s, refill_off = %s, cancel_at_pharmacy = due_on IS NOT NULL WHERE task_id = %s",
                         (user["sub"], f"not needed any more: {why}"[:400] + ". If it was already called in, cancel it at the pharmacy.", say, t["task_id"]))
        else:
            conn.execute("UPDATE tasks SET refill_off = %s, cancel_at_pharmacy = true WHERE task_id = %s", (say, t["task_id"]))
    for pid in {t["patient_id"] for t in tasks}:
        refill_news(conn, user, pid)


def stop(conn, user, med_id, reason, encounter=None, replaced_by=None, instead=None, one_eye=False, mistake=False):
    """Take one line off the list; it stays as history. Its prescription still waiting to be called in must not go out.
    instead: the line that comes in its place; one_eye: it is the same line for the other eye only; mistake: it was never this patient's. Returns the line with "unsent" (nobody had sent that prescription yet), "held" (it is on hold: perhaps sent), "refilled" (a refill by phone has been
    called in), "refill" (one was still to be called in), "owed" (_owed), "half" (it was left of a line for both eyes) and "twin" (the same line stands on the list a second time); None if it is not on the list any more."""
    m = conn.execute("UPDATE medications SET status = 'stopped', stopped_at = now(), stopped_by = %s, stopped_reason = %s, stopped_encounter = %s, "
                     "replaced_by = %s, mistake = %s WHERE med_id = %s AND status = 'active' RETURNING *", (user["sub"], reason, encounter, replaced_by, mistake, med_id)).fetchone()
    if not m:
        return None
    others = conn.execute("SELECT * FROM medications WHERE patient_id = %s AND status = 'active' ORDER BY encounter_id IS NOT NULL", (m["patient_id"],)).fetchall()
    if twin := next((x for x in others if x["eye"] == m["eye"] and _nothing_new(x, m) and _nothing_new(m, x)), None):      # the line was listed twice, and the other one goes on: so does its refill
        conn.execute("UPDATE tasks SET refill_of = %s WHERE refill_of = %s", (twin["med_id"], med_id))
    ours = [] if twin else conn.execute("SELECT * FROM tasks WHERE patient_id = %s AND kind = 'rx' AND starts_with(title, 'Refill') AND (refill_of = %s OR title = %s) AND (status = 'open' OR status = 'done' AND refill_off IS NULL AND done_at > now() - interval '90 days') FOR UPDATE",
                                        (m["patient_id"], med_id, refill_title(m))).fetchall()      # refills of this line, ordered on the phone (calls.py) or at a visit (refill); after a join the line may have stayed behind, so by its words too
    phone = {"refilled": any(t["status"] == "done" for t in ours), "refill": any(t["status"] == "open" for t in ours), "owed": _owed(conn, m), "half": False, "twin": bool(twin) and not instead}      # tell_pharmacy, apply
    say, part = CHANGED + instead if instead else STOPPED, bool(one_eye and instead)
    conn.execute("UPDATE tasks SET refill_off = %s, cancel_at_pharmacy = %s WHERE task_id = ANY(%s)", (AT_PHARMACY + instead if part else say, not part, [t["task_id"] for t in ours if t["status"] == "done"]))
    refills_over(conn, user, [t for t in ours if t["status"] == "open"], reason, say)
    came = [] if twin else conn.execute("UPDATE tasks SET refill_off = %s, cancel_at_pharmacy = cancel_at_pharmacy OR starts_with(refill_off, %s) WHERE patient_id = %s AND refill_of IS NOT NULL AND refill_off = ANY(%s) RETURNING 1",
                                        (say, AT_PHARMACY, m["patient_id"], [CHANGED + label(m), AT_PHARMACY + label(m)])).fetchall()      # this line was itself what comes instead
    if ours or came:
        refill_news(conn, user, m["patient_id"])
    if other := {"OD": "OS", "OS": "OD"}.get(m["eye"]):      # this is what was left of a line for both eyes: the pharmacy may still have that one
        phone["half"] = bool(conn.execute("SELECT 1 FROM tasks WHERE patient_id = %s AND kind = 'rx' AND title = %s AND created_at > now() - interval '90 days' AND strpos(detail, %s) > 0",
                                          (m["patient_id"], f"Tell the pharmacy it is stopped: {m['name']} {other}"[:300], f"Stopped: {label({**m, 'eye': 'OU'})}. ")).fetchone())
    if twin and not instead and not twin["encounter_id"]:      # the prescription is the one of the line that stays now, sent or not; its task is found by the words that were signed
        conn.execute("UPDATE medications SET encounter_id = %s, source = %s, erx_status = %s, name = %s, sig = %s WHERE med_id = %s", (m["encounter_id"], m["source"], m["erx_status"], m["name"], m["sig"], twin["med_id"]))
        return {**m, "unsent": False, "held": False, **phone}
    if not m["encounter_id"]:
        return {**m, "unsent": False, "held": False, **phone}
    where = "WHERE patient_id = %s AND encounter_id = %s AND kind = 'rx' AND status = 'open' AND title = ANY(%s) "
    mine = (m["patient_id"], m["encounter_id"], [rx_title(m), rx_title(m, failed=True)])
    # never put on hold = nobody has called it in; on hold (it has a date) = it may be at the pharmacy already
    unsent = conn.execute("UPDATE tasks SET status = 'cancelled', done_at = now(), done_by = %s, resolution = %s " + where + "AND due_on IS NULL RETURNING 1",
                          (user["sub"], f"not needed any more: {reason}"[:400] + ". If it was already called in, cancel it at the pharmacy.", *mine)).fetchall()
    held = conn.execute("UPDATE tasks SET detail = concat_ws(E'\n', detail, concat(current_date, ' NO LONGER WANTED (', %s::text, '): do not send it; if the pharmacy has it, cancel it there.')) "
                        + where + "RETURNING 1", (reason, *mine)).fetchall()
    return {**m, "unsent": bool(unsent), "held": bool(held), **phone}


_REPLACES = re.compile(r"CHANGED, it replaces: (.+?)\. Ask the pharmacy to cancel the old one\.")


def _owed(conn, m) -> str:
    """The older line that the pharmacy is still to be told to cancel. It was said only in this line's own prescription, which nobody has sent (or could not send) and which goes when the line does."""
    found = [_REPLACES.search(t["detail"] or "") for t in _unsent(conn, m)]
    return next((x[1] for x in found if x), "")


def _unsent(conn, m) -> list[dict]:
    """The task of this line's own prescription, if nobody has called it in: still open and never on hold, or closed as not done."""
    rx = conn.execute("SELECT status, due_on, detail FROM tasks WHERE patient_id = %s AND encounter_id = %s AND kind = 'rx' AND title = ANY(%s)", (m["patient_id"], m["encounter_id"], [rx_title(m), rx_title(m, failed=True)])).fetchall()
    return rx if all(t["status"] == "cancelled" or t["status"] == "open" and not t["due_on"] for t in rx) else []


def _replaces(conn, m) -> str:
    """The first line of a changed prescription: what the pharmacy has to cancel, if it can have it at all."""
    owed, never = _owed(conn, m), " (not sent)" if _unsent(conn, m) else ""
    return f"CHANGED, it replaces: {label(m)}{never}" + (f", and before that: {owed}" if owed else "") + (". Ask the pharmacy to cancel the old one.\n" if owed or not never else ". If that was called in all the same, ask the pharmacy to cancel it.\n")


def tell_pharmacy(m: dict, task, eye=None):
    """A prescription of ours that may have been sent: its refills would still be handed out. m: stop()'s answer."""
    if m["twin"]:      # the medicine goes on
        return
    if not (m["refilled"] if eye else m["owed"] or m["half"]) and (m["source"] != "signed visit" or m["unsent"] or m["held"]):   # never sent; or on hold, where the task itself now says so. A refill by phone: _pharmacy
        return
    side, rest = ("right", "OS") if eye == "OD" else ("left", "OD")
    task("rx", f"Tell the pharmacy it is stopped: {m['name']}" + (f" {eye}" if eye else ""), eye or m["eye"], "technician",
         f"Stopped: {label(m)}{f', and before that: {m['owed']}' if m['owed'] and not eye else ''}. " + ("The pharmacy may still have it as one prescription for both eyes. " if m["half"] and not eye else "") +
         (f"Only the {side} eye is stopped: tell the pharmacy it is for {rest} only now, and do not cancel the refills for {rest} as long as {rest} is on the medication list. Close with the pharmacy."
          if eye else "Refills left at the pharmacy would still be handed out: cancel them; close with the pharmacy, or say that none were left." + (" What is still on the medication list goes on." if m["half"] else "")))


def refill_lines(active: list[dict], meds: list) -> tuple[list[dict], list[str]]:
    """(the lines of the list that a note refills, what it calls a refill and the list does not hold word for word). The second is never prescribed: somebody looks again."""
    from . import same_again
    found = [(m, same_again.line_of(m, active)) for m in meds if m.refill]
    return list({r["med_id"]: r for _, r in found if r}.values()), [label(m) for m, r in found if not r]


def refill(conn, user, e, who: str, lines: list[dict], words: list[str], despite: dict, send, task):
    """Write the refills a signed visit orders, each a task of the technician like one ordered on the phone (calls.py). words: what was dictated, which alone says how many. despite: {med_id: the warnings about this very line that the physician went past}."""
    said = " ".join(f"“{w}”" for w in dict.fromkeys(words))
    how_many = (f"\nDictated: {said} How many bottles and how long: only what these words say, otherwise ask the physician." if said else "\nHow many bottles and how long was not said: ask the physician.")
    for r in lines:
        past = "".join(f"\nOrdered in spite of: {x}" for x in despite.get(r["med_id"], []))
        # one is on its way already and not called in yet: a second bottle was not asked for, but these words may say more than the first ones. Joined charts may list a line twice: its words count too
        # and a hold on it ends: the physician wants it now
        if conn.execute("UPDATE tasks SET detail = concat(detail, %s::text), due_on = least(due_on, CASE WHEN due_on IS NOT NULL THEN current_date END) WHERE patient_id = %s AND kind = 'rx' AND status = 'open' AND (refill_of = %s OR lower(title) = lower(%s)) AND refill_off IS NULL AND starts_with(title, 'Refill') RETURNING 1",
                        (f"\nOrdered again by {who} at the visit of {e['date_of_service']:%b %-d, %Y}: call in one refill, not two.{how_many}{past}", e["patient_id"], r["med_id"], refill_title(r))).fetchall():
            continue
        if send(r) == "sent":
            continue
        first = conn.execute("SELECT to_char(created_at, 'FMMon FMDD') AS day, due_on FROM tasks WHERE patient_id = %s AND kind = 'rx' AND status = 'open' AND lower(title) IN (lower(%s), lower(%s)) LIMIT 1", (e["patient_id"], rx_title(r), rx_title(r, True))).fetchone()
        t = task("rx", refill_title(r), r["eye"], "technician", f"REFILL ordered by {who} at the visit of {e['date_of_service']:%b %-d}, exactly as it stands on the medication list.{how_many}" + past
                 + ("\nAn earlier refill of this line is still to be cancelled at the pharmacy. This one is wanted." if to_cancel(conn, e["patient_id"], label(r)) else "")
                 + (f"\nThe prescription itself, ordered on {first['day']}, {'waits: the pharmacy may have it already' if first['due_on'] else 'is not called in yet'}. See that task first: one bottle now, not two." if first else "")
                 + "\nElectronic prescribing is not live. Print it for the physician's signature or call it in under the physician's authority; close with the pharmacy and how it was sent.")
        conn.execute("UPDATE tasks SET refill_of = %s WHERE task_id = %s", (r["med_id"], t))
    if lines:
        refill_news(conn, user, e["patient_id"])


def apply(conn, user, pid, eid, plan: list[dict], answers: list[tuple], send, task):
    """Write what /sign decided. plan: changes(). answers: [(row, eye)] the physician said is stopped. send(line) -> erx_status.
    task(kind, title, eye, role, detail) makes a task of this visit."""
    def add(line, status, note=""):
        new = _insert(conn, pid, eid, line, status, "signed visit")
        if status in ("not-sent", "failed"):
            task("rx", rx_title(line, status == "failed"), line["eye"], "technician",
                 note +
                 "Electronic prescribing is not live. Print it for the physician's signature or call it in "
                 "under the physician's authority; close with the pharmacy and how it was sent.")
        return new["med_id"]

    for c in plan:
        new = add(c["line"], send(c["line"]), _replaces(conn, c["old"]) if c["old"] else "")
        if c["old"]:
            stop(conn, user, c["old"]["med_id"], "directions changed at a signed visit", eid, new, instead=label(c["line"]))
    for row, eye in answers:
        side, rest = ("right", "OS") if eye == "OD" else ("left", "OD")
        m = stop(conn, user, row["med_id"], f"stopped for the {side} eye at a signed visit, the other eye goes on" if eye else "stopped at a signed visit", eid,
                 instead=label({**row, "eye": rest}) if eye else None, one_eye=bool(eye))
        if not m:
            continue
        if eye:
            other = add({**m, "eye": rest}, "not-sent" if m["unsent"] or m["held"] or m["refill"] else "n/a", (f"CHANGED, it replaces: {m['owed']}. Ask the pharmacy to cancel the old one.\n" if m["owed"] else "") + (f"The prescription for both eyes was on hold ({label(m)}). If the pharmacy already has it, "
                f"tell them it is for {rest} only now; if not, send this one instead.\n" if m["held"] else ""))
            if m["use_kind"]:      # what he said about using it goes on with the line
                conn.execute("UPDATE medications SET use_kind = %s, use_words = %s, use_on = %s, use_by = %s, use_encounter = %s WHERE med_id = %s", (*(m[k] for k in ("use_kind", "use_words", "use_on", "use_by", "use_encounter")), other))
        tell_pharmacy(m, task, eye)
