"""The page a patient takes home, written from the signed note (migration 044).

The medicines come first: which eye, how to use it, and whether it was prescribed today, changed, goes on or is stopped. Then what was done, the diagnosis in the code's official
words, the plan as the doctor wrote it, the next visit, tests still to come and whom to call. Nobody writes it and nothing is summarised: every line is something a physician
signed or something that stands on the chart. Where the clinic has not written down what a patient needs to know ("which eye?"), the page says "ask us" and the person who prints it is told.

A page that was printed and is not true any more (the note was corrected, a medicine was stopped later) becomes one task for the front desk: the patient has the old one at home.
"""
import hashlib
import logging
import re
from uuid import UUID

from fastapi import Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import audit, auth, cds, coding, db, glasses, letters, logsafe, med_list, own_words, told_meds, treatments
from .main import FRONT, _task, app, conn_for
from .textcheck import required_text, trim

log = logging.getLogger("ehr")

EYES = {"OD": "right eye", "OS": "left eye", "OU": "both eyes"}
ASK = "ask us before you leave"

# ---------- words a patient can read ----------
# Only abbreviations with one meaning are written out; anything else stays as signed (and the front desk is told, see _odd).
_TIMES = {"bid": "twice a day", "tid": "three times a day", "qid": "four times a day", "qd": "once a day", "qod": "every other day", "qhs": "at bedtime", "qam": "every morning",
          "qpm": "every evening", "prn": "as needed", "qh": "every hour"}
_DOTTED = re.compile(r"\b(?:[bqt]\.\s?[iho]\.\s?[ds]|p\.\s?r\.\s?n|p\.\s?o)\b(?:\.(?!\s+(?-i:[A-Z])))?", re.I | re.A)
_TIME = re.compile(rf"\b({'|'.join(_TIMES)})\b", re.I | re.A)
_EVERY = re.compile(r"\bq\s?(\d{1,2})(?:\s?-\s?(\d{1,2}))?\s?(?:hours?|hrs?|h)\b", re.I | re.A)
_FOR = re.compile(r"\bx\s?(\d{1,2})\s?(days?|weeks?|months?|d|w|wks?)\b", re.I | re.A)
_UNITS = {"d": "day", "w": "week", "wk": "week", "wks": "week"}
# every word that directions may hold without anybody having to explain it
_KNOWN = (own_words._DIR - {*_TIMES, "q", "gtt", "hs", "od", "os", "ou"}) | set("""or if use apply instill place put insert take keep shake well stop taper reduce decrease increase only not no than less thin small amount
    continue gone finished empty bottle tube refrigerate water glass least weaker stronger strength dose doses eyedrop eyedrops ointment gel tab tabs cap caps mcg hrs hr mins min remove contact contacts lens lenses wait surgery
    procedure sunday monday tuesday wednesday thursday friday saturday""".split())


def plain(text: str | None, directions=False) -> str:
    """The same words with the doctors' shorthand for "how often" written out."""
    def lasting(m):
        unit = _UNITS.get(m[2].lower(), m[2].lower().rstrip("s"))
        return f"for {m[1]} {unit}{'' if m[1] == '1' else 's'}"
    t = _DOTTED.sub(lambda m: re.sub(r"[.\s]", "", m[0]), re.sub(r"\s*\u00d7\s*(?=\d)", " x ", trim(text or "")))
    t = _EVERY.sub(lambda m: "every hour" if m[1] == "1" and not m[2] else f"every {m[1]}{f' to {m[2]}' if m[2] else ''} hours", t)
    if directions:      # in a plan "x 3 months", "po" and "hs" can be something else
        t = re.sub(r"\b(\d+)(gtts?)\b", r"\1 \2", _FOR.sub(lasting, t), flags=re.I)
        for short, words in ((r"\bgtts\b", "drops"), (r"\bgtt\b", "drop"), (r"\bpo\b", "by mouth"), (r"\bhs\b(?!\W+(?:kerat|epith|strom|irit|uveit|zoster|simplex|disease))", "at bedtime")):
            t = re.sub(short, words, t, flags=re.I)
    return _TIME.sub(lambda m: _TIMES[m[1].lower()], t)


def _odd(how: str, eye: bool) -> list[str]:
    """What is left in directions that a patient may not know. OD, OS and OU are explained at the foot of the page, but "1 tablet OD" is not an eye."""
    words = [w.strip(".:'\"").lower() for w in re.split(r"[\s,;()/+-]+", how)]
    steps = re.findall(r"\d+(?:\s*[-,]\s*\d+){2,}", how)                       # "4-3-2-1": how often in which week
    return steps + list(dict.fromkeys(w for w in words if w and w not in _KNOWN and not (eye and w in ("od", "os", "ou")) and not re.fullmatch(r"[\d.]+%?", w)))


# ---------- the medicines ----------

# A doctor who writes "increase timolol to three times a day", or "no timolol until she has seen her cardiologist", and changes no line of the list, would send the patient home with the old directions, printed.
# No reading of the plan finds all of these (three reviews). So the plan stands ABOVE the list, word for word, and counts; the list never says "no change", only "on your list";
# and a sentence about a line is quoted beside it, unless it plainly goes on with it, every word known.
_ON = re.compile(r"^\W*(?:(?:plan|we|i|will|shall|please|and|also|then|she|he|they|patient|pt|should|may|can|to|ok|okay)\W+)*(?:cont|continue[sd]?|continuing|keep(?: (?:on|using|taking))?|stay on|remain on|refill(?:ed)?|carry on|maintain|"
                 r"no changes? (?:to|in)|unchanged|same|doing well on|good response to|on|use|take)\b", re.I)
_PLAINLY = re.compile(r"\b(?:cont|continu\w*|keep|stay|remain|refill\w*|carry|maintain|changes?|unchanged|same|well|response|on)\b", re.I)     # "use" and "take" go on only with the very directions of the line
_WELL = re.compile(r"^\W*(?:(?:doing|healing|looks?) (?:very )?well\b\W*(?:and\b\W*)?)?(?:(?:the )?(?:iops?|pressures?|glaucoma|vision|exam|eyes?|drops?)\W+(?:(?:is|are|looks?|remains?|very|well|nicely)\W+)*(?:at goal|at target|controlled|stable|good|fine|excellent)\b\W*(?:and\b\W*)?)?", re.I)
_LATER = re.compile(r"\W+(?:(?:and|then)\W+)*(?:recheck|return|rtc|f/u|follow[- ]?up|come back|see (?:her|him|them|you) back|oct|hvf|visual fields?|dilated exam)\b((?:\W+(?:recheck|return|follow|up|back|iops?|pressures?|check|in|and|with|for|at|the|next|visit|"
                    r"an?|\d+|one|two|three|four|six|twelve|weeks?|months?|mo|wks?|years?|oct|hvf|visual|fields?|dilated|exam|photos|nerve|macula|rnfl))*)\W*$", re.I)
_SMALL = set("""and plus also the her his your all current present same using taking with on drop drops gtt gtts eyedrops eye eyes for now as before is directed prescribed unchanged regimen treatment management care in to of ophthalmic
    solution ointment gel each dose therapy medication medications meds well today glaucoma continue continued continues change changes 1 one""".split())
_HANGS = {"if", "until", "only", "not", "no", "stop", "taper", "reduce", "decrease", "increase", "then", "more", "less", "than", "or", "gone", "finished", "empty", "wait", "both", "start", "starting", "begin", "beginning", "add", "strength",
          "stronger", "weaker", "surgery", "procedure", "remove"}
_CHANGES = re.compile(r"\b(?:increas\w*|decreas\w*|reduc\w*|cut|taper\w*|stop\w*|hold\w*|skip\w*|no|not|never|only|instead|switch\w*|replac\w*|chang\w*|discontinu\w*|d/c|dc|avoid\w*|off|every|once|twice|times|daily|nightly|hourly|bid|tid|qid|qd|qhs|left|right|both|"
                      r"o[dsu]|until|unless|if|pause\w*|double\w*|half|more|less|start\w*|restart\w*|resum\w*|begin\w*|add\w*|come|leave|last|drop|move\w*|for|without|wheez\w*|allerg\w*|\d+(?:\.\d+)?\s?%)\b", re.I | re.A)
_START = re.compile(r"\b(?:start|starting|begin|add)\b(?! (?:to )?taper)", re.I)
_MORE = re.compile(r"\b(?:(?:eye ?)?drops?|ointments?|gel|steroids?|antibiotics?|antivirals?|medicines?|medications?|meds|tears|pills?|tablets?|capsules?|vitamins?|supplements?|nsaids?|beta[- ]?blockers?|cream|muro|refresh|systane|"
                   r"pf|brim|ats|caps?|tapers?|tapering|doses?|(?:once|twice|times) (?:an?|per|each) (?:day|week)|once daily|every other day|(?:right|left) eye only|only (?:in )?the (?:right|left) eye|(?:(?:nothing|anything)(?! much| new)(?: \w+){0,3}|not(?: else)?(?: (?:put|use|instill)(?: \w+){0,2})?) (?:in|into) (?:the |your |that |either )?(?:(?:right|left|other|operated) )?eyes?|twice|hourly|bid|tid|qid|qhs|from now on|"
                   r"(?:use|stop|hold|skip|take|cut|start|restart|resume|increase|decrease|reduce) (?:it|them|this|that|these|those|back))\b", re.I | re.A)
_NO_MEDICINE = re.compile(r"\b(?:compress\w*|scrubs?|wipes?|amsler|hygiene|massage|patch\w*|exercises?|screens?|sunglasses|drops? (?:foot|out))\b|\bdilated with drops?(?: today)?\W*(?:$|vision\b)", re.I)
_NO_EYE_NEEDED = re.compile(r"\b(?:\d+ ?g|areds|vitamins?|omega|fish oil|supplements?|lutein|compress\w*|scrubs?|wipes?)\b", re.I)
_EYE_DRUGS = set("""timolol levobunolol carteolol metipranolol betaxolol dorzolamide brinzolamide brimonidine apraclonidine latanoprost latanoprostene bimatoprost travoprost tafluprost netarsudil pilocarpine omidenepag
    moxifloxacin gatifloxacin besifloxacin ofloxacin levofloxacin ciprofloxacin tobramycin gentamicin polymyxin trimethoprim bacitracin neomycin natamycin prednisolone difluprednate loteprednol fluorometholone dexamethasone
    ketorolac bromfenac nepafenac diclofenac flurbiprofen olopatadine ketotifen alcaftadine azelastine bepotastine epinastine cyclosporine lifitegrast perfluorohexyloctane atropine cyclopentolate homatropine tropicamide
    trifluridine ganciclovir cenegermin""".split())
_SIDES = re.compile(r"\b(o[dsu])\b|\b(right|left|both) eyes?\b", re.I | re.A)
_SIDE = {"right": "OD", "left": "OS", "both": "OU"}
_TELLS = re.compile(r"^\W*(?:(?:plan|we|i|will|shall|please|patient|pt|to|should|can)\W+)*(?:start|starting|begin|add|prescribe|try|use|take|restart|resume|increase|decrease|reduce)\b", re.I)
_ONE_EYE = re.compile(r"\b(?:right|left) eye only\b|\bo[ds] only\b|\bonly (?:in |to )?(?:the )?(?:(?:right|left) eye|o[ds])\b", re.I)
_ASIDE = re.compile(r"[,;](?!\W*(?:(?:in|to) )?(?:the )?(?:right|left|both|o[dsu])\b)|\b(?:then|and (?!(?:the )?(?:right|left|o[ds])\b)|because|for (?!(?:the )?(?:right|left|both|o[dsu])\b|an?\b|\d|one|two|three|four|five|six|seven|eight|nine|ten))", re.I)
_COUNT = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen".split())} | {"another": 1, "twenty": 20, "twenty one": 21, "twenty-one": 21, "thirty": 30}
_NUMBER = rf"\d{{1,3}}|{'|'.join(sorted(_COUNT, key=len, reverse=True))}"
_LASTS = re.compile(rf"(?<!every )(?<!q)(?<!in )(?<!\d/)\b(?:(?:for|after|the next) )*({_NUMBER}|(?<=for )an?|(?<=after )an?)\s*(?:(?:to|or|-)\s*({_NUMBER})\s*)?(?:more )?(hour|hr|day|week|wk|month)s?\b", re.I)
_DAYS = {"hour": 1 / 24, "hr": 1 / 24, "day": 1, "week": 7, "wk": 7, "month": 31}
_SAME = ((r"\b(?:(?:every|each|at) night|nightly|before (?:bed|sleep)(?:time)?|at hs)\b", "at bedtime"), (r"\bevery 12 hours\b", "twice a day"), (r"\bevery 8 hours\b", "three times a day"), (r"\bevery 6 hours\b", "four times a day"),
         (r"\bevery 24 hours\b", "once a day"), (r"\b(?:1|one) drops?\b", " "), (r"\b(?:in|into|to) (?=(?:the |your |her |his )?(?:right|left|both|o[dsu])\b)", " "))


def _named(text: str | None) -> frozenset:
    return cds.read(text or "").ingredients


def _drugs(name: str) -> frozenset:
    """What a line of the list contains; its own words when no table knows it."""
    return _named(name) or med_list.drugs(name)


def _about(text: str, name: str) -> bool:
    """Does this sentence speak of the medicine? By what it contains, or by the very word on the list ("PF") when no table knows that."""
    return bool(_named(text) & _named(name)) if _named(name) else _drugs(name) <= set(re.findall(r"[a-z0-9]+", text.lower()))


def _eye_medicine(r) -> bool:
    kind = med_list._kind(r)
    return kind == "eye" or kind is None and bool(_EYE_DRUGS & {w for x in _named(r["name"]) for w in x.split()})


def _parts(sentence: str, own: str) -> list:
    """The sentence as words; a drug, or the name of this line, is one piece: (the ingredients, or None for a word; the words)."""
    words, out, i = re.findall(r"\d*\.?\d+\s?%|[a-z0-9.']*[a-z0-9]", sentence.lower()), [], 0
    name = [w for w in re.findall(r"\d*\.?\d+\s?%|[a-z0-9.']*[a-z0-9]", own.lower()) if "%" not in w]
    while i < len(words):
        for n in range(4, 0, -1):
            piece = words[i:i + n]
            if len(piece) == n and (piece == name or " ".join(piece) in cds.NAMES or n == 1 and _named(piece[0])):
                out.append((_drugs(own) if piece == name else _named(" ".join(piece)), piece))
                i += n
                break
        else:
            out.append((None, [words[i]]))
            i += 1
    return out


def _directions(text: str | None, eye: str) -> tuple:
    text = plain(text, True).lower()
    for a, b in _SAME:
        text = re.sub(a, b, text)
    return med_list._directions(text, eye)


def _goes_on(sentence: str, r) -> bool:
    """"Continue latanoprost at bedtime both eyes, recheck in 3 months": said with this line's own directions, and nothing else said. Every word has to be known: "continue timolol unless she wheezes" is not it."""
    sentence = _LATER.sub("", _WELL.sub("", re.sub(r"\bboth eyes?\b", "OU", sentence, flags=re.I)))
    mine = _drugs(r["name"])
    if new := _START.search(sentence):                                       # "continue latanoprost, start timolol twice a day": of another drug, and only that
        rest = _parts(sentence[new.end():], r["name"])
        if not rest or not rest[0][0] or any(d & mine if d else not _known(w[0]) or w[0] in ("same", "all", "each") for d, w in rest):
            return False
        sentence = sentence[:new.start()]
    m = _ON.match(sentence)
    parts = []                                                               # [is it this drug, the words behind it]
    for drug, words in _parts(sentence[m.end():] if m else sentence, r["name"]):
        if drug:
            parts.append((bool(drug & mine), []))
        elif not _known(words[0]):
            return False
        elif parts:
            parts[-1][1].append(words[0])
        elif words[0] not in _SMALL:
            return False
    if not any(ours for ours, _ in parts):
        return False
    for i, (ours, some) in enumerate(parts):
        if not ours:
            continue
        if not {w.replace(" ", "") for w in some if "%" in w} <= set(re.findall(r"[\d.]+%", r["name"].replace(" ", ""))):
            return False
        rest = next((x for _, x in parts[i:] if set(x) - {"and", "plus", "also"}), [])      # "continue A and B twice a day": of both
        said = _directions(" ".join(w for w in rest if "%" not in w and (w not in _SMALL or w in ("eye", "eyes", "drop", "drops", "1", "one")) and w not in r["name"].lower().split()), r["eye"])
        if said != _directions(r["sig"], r["eye"]) and (said or not m or not _PLAINLY.search(m[0])):
            return False
    return True


def _rate(text: str | None) -> float | None:
    """How often a day, when the words say it once and plainly. None for a taper, "4 to 6 times", "once a week" and whatever else is not one number."""
    text = re.sub(rf"\b(?:{'|'.join(sorted((w for w in _COUNT if ' ' not in w), key=len, reverse=True))})\b", lambda m: str(_COUNT[m[0]]), plain(text, True).lower())
    text = text.replace("once", "1 times").replace("twice", "2 times")
    if re.search(r"\d ?(?:-|to|or) ?\d|\d \d|\b(?:other|second|third|\d+) (?:day|night|morning|evening)\b|\b(?:a|an|per|each|every|1) (?:week|month)\b|weekly|monthly", text):
        return None
    found = {float(n) for n in re.findall(r"\b(\d+) ?(?:times|x)\b", text)} | {24 / int(n) for n in re.findall(r"\bevery (\d+) ?(?:hours|hrs?|h)\b", text) if int(n)} | ({24.0} if re.search(r"\bhourly|every hour\b", text) else set())
    parts = set(re.findall(r"\b(morning|noon|afternoon|evening|night)s?\b", re.sub(r"\bnightly|bedtime\b", "night", text)))
    if len(parts) > 1 and not found and not re.search(r"\bor\b", text):
        return float(len(parts))
    if len(parts) > 1 and found != {len(parts)} or parts and found - {1.0, float(len(parts))}:         # "every morning and evening", "three times a day and at bedtime"
        return None
    if not found and re.search(r"\bdaily|nightly|at bedtime|(?:every|each) (?:day|night|morning|evening)\b", text):
        return 1.0
    return found.pop() if len(found) == 1 else None


def _sides(text: str) -> set:
    found = {(m[1] or _SIDE[m[2].lower()]).upper() for m in _SIDES.finditer(text)}
    return {"OD", "OS"} if "OU" in found else found


def _known(w: str) -> bool:
    return (w in _SMALL or w in _KNOWN or w in _TIMES or w in ("q", "hs", "od", "os", "ou") or bool(re.fullmatch(r"[\d.]+ ?%?|q\d+h?", w))) and w not in _HANGS


def _only_this(sentence: str, verb: re.Pattern, r) -> str | None:
    """The words behind the verb, when the sentence names this medicine and no other, and every word is known. None = it says more than we can judge."""
    sentence = _LATER.sub("", re.sub(r"\bboth eyes?\b", "OU", sentence, flags=re.I))
    m = verb.match(sentence)
    parts = _parts(sentence[m.end():] if m else sentence, r["name"])
    mine = _drugs(r["name"])
    if [d for d, _ in parts if d] == [mine] and all(d or _known(w[0]) for d, w in parts):
        return " ".join(w for d, some in parts for w in ([] if d else some))
    return None


def _against(sentence: str, r) -> bool:
    """"Start timolol once a day left eye", and what was prescribed is "right eye, twice a day": the plan or the prescription was corrected, and not the other. Only what is plain: "how often" only when every word is known, the eye also
    beside unknown words, when only the wrong one is named ("start prednisolone right eye for 1 week, then stop", prescribed for the left)."""
    if [d for d, _ in _parts(sentence, r["name"]) if d] != [_drugs(r["name"])]:
        return False                                                         # of two drugs: which words belong to which?
    first = _ASIDE.split(sentence)[0]                                    # "..., recheck pressure right eye", "for amblyopia of the right eye": not the eye of the drug
    mine, eyes = _sides(r["eye"]) if r["eye"] in EYES else set(), _sides(first)
    if _TELLS.match(sentence) and mine and eyes and not re.search(r"\b(?:not?|never|except|avoid|stop(?= (?:it|the)))\b", sentence, re.I) and (not eyes & mine or len(eyes) == 1 and len(mine) == 2 and _ONE_EYE.search(first)):
        return True
    if (rest := _only_this(sentence, _TELLS, r)) is None:
        return False
    eyes = _sides(rest)
    said, signed = _rate(rest), _rate(r["sig"])
    if re.search(r"\b(?:right|left)\b(?! eyes?\b)", rest):                 # "in the right and left eyes"
        eyes = set()
    near = 2 if re.search(r"\b(?:awake|wa)\b", f"{rest} {r['sig']}", re.I) else 1       # "every 4 hours while awake" is about four times a day
    return bool(mine and eyes and eyes != mine or said and signed and max(said, signed) > near * min(said, signed))


def _loose(sentence: str) -> bool:
    """"Cut the steroid drop to twice a day", "use it three times a day": something about a medicine, and the page cannot say which. "Continue current drops" is not it."""
    if _named(sentence) or not _MORE.search(sentence) or _NO_MEDICINE.search(sentence):
        return False
    left = _LATER.sub("", _WELL.sub("", sentence))
    m = _ON.match(left)
    return bool(left.strip()) and not (m and set(re.findall(r"[a-z0-9']+", left[m.end():].lower())) <= _SMALL)


def _days(sig: str | None) -> float | None:
    """How long directions last in all ("four times a day for 1 week, then twice a day for 1 week"). None when their last step has no end."""
    steps = [x for x in re.split(r"\bthen\b|[,;]", plain(sig, True)) if x.strip()]
    if steps and re.fullmatch(r"\W*(?:and )?(?:stop|off)\W*", steps[-1], re.I):
        steps.pop()
    if steps and re.search(r"\buntil (?:it is |they are |all )?(?:gone|finished|empty|used up)\b", steps[-1], re.I):
        return 30                                                            # a bottle
    found = [_LASTS.search(x) for x in steps]
    if not found or not found[-1]:
        return None
    number = lambda w: int(w) if w.isdigit() else _COUNT.get(w.lower(), 1)
    return sum(number(m[2] or m[1]) * _DAYS[m[3].lower()] for m in found if m)


def _medicines(rows, everything, e, days: dict, plan: list[str], fixes: list[str], kept: list[str], old: list[tuple], questions: list[tuple]) -> tuple[list[dict], list[str], list[str]]:
    """(the table, other medicines on the list, what the front desk has to know). From the chart's list, which signing changed, so the page and the chart cannot say two things. `rows`: what is on the list, and what was
    stopped since the morning of the visit; `kept`: asked while signing, and the physician said that it stays; `days`: the visits of this day and their signed lines; `old`: what the visit before said, [(day, until when it counts, sentence)];
    `questions`: [(the line, how it was answered, its visit)]."""
    asked = lambda r: [q for q in questions if (label := med_list.label(r)) == q[0] or len(q[0]) > 240 and label.startswith(q[0])]
    known = [_drugs(r["name"]) for r in everything if r["recorded_at"] < e["signed_at"]]
    here = {r["med_id"] for r in rows if r["encounter_id"] in days}
    signed = {r["med_id"] for r in rows if r["med_id"] in here and (r["name"], r["eye"], r["sig"] or "") in days[r["encounter_id"]]}
    old_of = {}
    for r in rows:
        if r["replaced_by"]:
            old_of.setdefault(r["replaced_by"], []).append(r)
    active = [r for r in rows if not r["stopped_at"]]
    eyes = lambda r: {"OD", "OS"} if r["eye"] == "OU" else {r["eye"]}
    alike = lambda a, b: _drugs(a["name"]) == _drugs(b["name"]) and not med_list._elsewhere(a, b)
    meet = lambda a, b: bool(eyes(a) & eyes(b)) or "NA" in (a["eye"], b["eye"])
    says = lambda r: (med_list.product(r["name"]), med_list._numbers(r["name"]), _directions(r["sig"], r["eye"]))
    # the same bottle: "timolol" and "timolol 0.5%" may be one, an ointment is not the drops, 0.25% is not 0.5%
    bottle = lambda a, b: med_list.product(a["name"]) == med_list.product(b["name"]) and (med_list._numbers(a["name"]) == med_list._numbers(b["name"]) or not (med_list._numbers(a["name"]) and med_list._numbers(b["name"])))
    table, other, tell, seen = [], [], [], []
    ask = ASK[0].upper() + ASK[1:]

    def line(r, status, was=None, how=None, eye=None):
        drop = _eye_medicine(r)
        said = {(m[1] or _SIDE[m[2].lower()]).upper() for m in _SIDES.finditer(r["sig"] or "")} if drop else set()
        if r["eye"] == "NA" and len(said) == 1:
            r = {**r, "eye": next(iter(said))}                               # "one drop in the right eye"
        elif r["eye"] in EYES and said - {r["eye"]} and not (r["eye"] == "OU" and said >= {"OD", "OS"}) and status != "Stop" and how is None:
            eye = f"which eye? {ASK}"
            tell.append(f"{r['name']}: the list says {EYES[r['eye']]}, but its directions say \u201c{r['sig']}\u201d. Ask the physician which eye.")
        if how is None and status != "Stop":
            how = plain(r["sig"], True) if med_list._directions(r["sig"], r["eye"]) else "as before" if r["before"] and re.search(r"continu|same|unchanged|before", r["sig"] or "", re.I) else ""
            if not how:
                tell.append(f"{r['name']}: no directions are written down. Ask the physician before the patient leaves.")
            if r["eye"] not in EYES and (drop or r["med_id"] in here and med_list._kind(r) != "body" and not _NO_EYE_NEEDED.search(r["name"])):
                tell.append(f"{r['name']}: the eye is not written down. If it goes into an eye, ask the physician which one.")
            if odd := _odd(how, drop):
                tell.append(f"{r['name']}: \u201c{'\u201d, \u201c'.join(odd)}\u201d in the directions may not be clear to the patient. Explain it.")
        table.append({"name": r["name"], "eye": eye if eye is not None else EYES.get(r["eye"]) or (f"which eye? {ASK}" if drop and status != "Stop" else ""), "status": status, "was": was,
                      "how": "" if status == "Stop" else how or f"how to use it: {ASK}"})

    for i, r in enumerate(rows):
        if r["stopped_at"] and r["replaced_by"] not in here:                 # a replaced one: its new line says what it was
            # the same bottle can go on: in the other eye, in a new line, or because it had been on the list twice
            still = [a for a in active + [x for x in rows[i + 1:] if x["stopped_at"] and x["med_id"] in here] if alike(a, r) and (bottle(a, r) or a["med_id"] in here and (meet(a, r) or r["med_id"] in here))]
            left = set() if still and "NA" in (r["eye"], *(a["eye"] for a in still)) else eyes(r).difference(*map(eyes, still))
            for a in still:
                if meet(a, r) and a["med_id"] in here and r not in old_of.get(a["med_id"], []):
                    old_of.setdefault(a["med_id"], []).append(r)
            if not left:
                continue
            r = {**r, "eye": "OU" if len(left) == 2 else left.pop()}
            late = f"on {_day(r['stopped_on'])}, after this visit" if r["stopped_encounter"] not in days and r["stopped_at"] >= e["signed_at"] else None
            # "do not use it any more" only on a physician's word. The staff also take lines off to tidy the list: "Zestril" becomes "lisinopril", one was typed into the wrong chart
            # and "Stop timolol." in the plan is no proof either: it may be the tablet, the other eye, or taken back a sentence later. It stands above, word for word
            if r["mistake"]:                                                 # never this patient's: said only where a paper that they may have at home names it
                if r["on_paper"]:
                    line(r, "Ask us", was=f"taken off your list {late or 'at this visit'}", how="This medicine was on your list by mistake. If you use it, ask us.")
                    tell.append(f"{r['name']} had been on this patient's list by mistake, and an earlier page, or what they were told since, may name it. Tell the patient, and take the old page back.")
            elif r["stopped_encounter"] or r["by_doctor"]:
                line(r, "Stop", was=late and f"stopped {late}")
            elif r["that_day"] and not late and not r["encounter_id"]:
                pass                                                         # typed in and taken off again before anybody signed
            else:
                if _eye_medicine(r) or r["ours"]:                   # a tablet of another doctor is none of our business; one that was prescribed here is on a paper at home
                    line(r, "Ask us", was=f"taken off your list {late or 'at this visit'}", how=f"{ask} whether you still use it.")
                tell.append(f"{r['name']} was taken off the list by the staff (\u201c{r['stopped_reason'] or 'no reason'}\u201d), not by a physician. If the patient has to stop it, say so and write it on the paper.")
    for r in active:
        name, label, mine = r["name"], med_list.label(r), _drugs(r["name"])
        twins = [a for a in active if a is not r and alike(a, r) and meet(a, r)]
        if any(a["med_id"] in seen and a["eye"] == r["eye"] and says(a) == says(r) for a in twins):
            continue                                                         # on the list twice, word for word
        seen.append(r["med_id"])
        about = [x for x in plan if _about(x, name)]
        again = (name, r["eye"], r["sig"] or "") in days[e["encounter_id"]]
        settled = r["encounter_id"] == e["encounter_id"] or again or bool(about)                       # what this visit says counts, not the one before
        before = [] if settled else [(day, x) for day, until, x in old if r["recorded_at"] < until and _about(x, name) and _CHANGES.search(x) and not _goes_on(x, r)]
        listed = ", ".join(x for x in (EYES.get(r["eye"]), plain(r["sig"], True)) if x)
        # a question of an earlier visit is over when the physician goes on with it today, prescribes it again, or was asked while signing
        question = None if r["encounter_id"] == e["encounter_id"] else next((q for q in asked(r) if q[2] == e["encounter_id"] or not (again or label in kept or about and all(_goes_on(x, r) for x in about))), None)
        # one sentence, one line of this medicine: with two ("four times a day right eye", "twice a day left eye") each may be right
        wrong = r["med_id"] in signed and len(about) == 1 and not any(a is not r and _drugs(a["name"]) & mine for a in rows if not a["replaced_by"]) and _against(about[0], r)
        began = f"started on {_day(r['recorded_on'])}" if r["before"] and _days(r["sig"]) is not None else None      # "for 1 week, then ...": the patient has to know since when
        if question and not question[1]:
            line(r, "Ask us", how=f"Is it stopped? {ask}.")
            tell.append(f"Nobody has said yet whether this is stopped: {label}. Ask the physician before the patient leaves.")
        elif question:
            line(r, "Ask us", how="Is it stopped? The answer is known now: ask us.")
            tell.append(f"{label}: the question whether it is stopped was closed with \u201c{question[1]}\u201d, and it is still on the list. Tell the patient, and write it on the paper.")
        elif r.get("use_kind") == "not using" and r["med_id"] not in signed and not (about and all(_goes_on(x, r) for x in about)):   # the list says "at bedtime", the patient said that they stopped: the paper must not say either as if it were settled
            line(r, "Ask us", was=f"on your list: {listed}" if listed else None, how=f"You told us that you do not use this now. {ask} whether to go on with it.")
            tell.append(f"{label}: {told_meds.used(r)}. Ask the physician whether it goes on, before the patient leaves.")
        elif r["med_id"] not in signed and any(says(a) != says(r) or a["eye"] != r["eye"] for a in twins):
            line(r, "Ask us", was=f"on your list: {listed}" if listed else None, how=f"This medicine is on your list more than once. {ask} which one counts.")
            tell.append(f"{name} is on the list more than once for the same eye. Ask the physician which one counts, and take the other one off the list.")
        elif wrong:
            line(r, "Read this", was=f"prescribed: {listed}", eye="", how=f"Your doctor wrote: \u201c{plain(about[0])}\u201d")
            tell.append(f"{name}: the plan says \u201c{about[0]}\u201d, but the prescription is \u201c{label}\u201d. Ask the physician which one is right before the patient leaves.")
        elif not before and (had := [x for x in old_of.get(r["med_id"], []) if says(x) != says(r) or x["eye"] != r["eye"] or x["name"].lower() != name.lower()]):
            line(r, "Changed", was="before: " + "; ".join(dict.fromkeys(", ".join(([x["name"]] if x["name"].lower() != name.lower() else []) + ([EYES[x["eye"]]] if x["eye"] != r["eye"] and x["eye"] in EYES else [])
                                                                                  + [plain(x["sig"], True) or "no directions on file"]) for x in had)))
        elif not before and r["med_id"] in signed:
            line(r, "New" if not any(k & mine for k in known) and any(_START.search(x) and not _ON.match(x) for x in about) else "Prescribed today")
        elif not r["before"] and not about and r["eye"] == "NA" and not _eye_medicine(r):
            other.append(name)                                               # a tablet that somebody else prescribes, written down since
        elif not r["before"]:
            line(r, "Added later", was=f"added on {_day(r['recorded_on'])}, after this visit")
        elif before or not all(_goes_on(x, r) for x in about):
            quoted = [(f"on {day}", x) for day, x in before] or [("", x) for x in about if not _goes_on(x, r)]
            line(r, "Read this", was=f"until now: {listed}" if listed else None, eye="", how=" ".join(f"Your doctor wrote{on and ' ' + on}: \u201c{plain(x)}\u201d" for on, x in quoted))
            tell.append(f"{name}: the doctor wrote{' ' + quoted[0][0] if before else ''} \u201c{' '.join(x.rstrip('.') + '.' for _, x in quoted)}\u201d, and the list says \u201c{label}\u201d. Ask the physician what the patient should do, "
                        "and correct the list if it is wrong: the page of the next visit follows the list.")
        elif (n := _days(r["sig"])) is not None and (e["date_of_service"] - r["recorded_on"]).days > n:
            line(r, "Ask us", was=f"on your list: {listed}, {began}", how=f"This was for a limited time. {ask} whether you still need it.")
            tell.append(f"{name}: its directions ended before this visit ({label}), but it is still on the list. Ask the physician whether it goes on.")
        elif about or r["med_id"] in here or _eye_medicine(r) or med_list._kind(r) != "body" and r["source"] == "signed visit":
            line(r, "On your list", was=began)
        else:
            other.append(name)
    order = ["New", "Prescribed today", "Changed", "Read this", "Ask us", "Added later", "On your list", "Stop"]
    return sorted(table, key=lambda x: order.index(x["status"])), other, tell


# ---------- the page ----------

def _day(d) -> str:
    return f"{d:%B} {d.day}, {d.year}"


_NEWEST = "SELECT encounter_id FROM encounters WHERE patient_id = %s AND status IN ('signed', 'billed') ORDER BY date_of_service DESC, signed_at DESC LIMIT 1"


def _before(conn, e) -> list[dict]:
    """The visit before this one, and the others of the same day: what they left open is still open."""
    return conn.execute("WITH v AS (SELECT encounter_id, date_of_service, signed_at FROM encounters WHERE patient_id = %(p)s AND status IN ('signed', 'billed') AND (date_of_service, signed_at) < (%(d)s, %(s)s)) "
                        "SELECT * FROM v WHERE date_of_service = %(d)s OR date_of_service = (SELECT max(date_of_service) FROM v WHERE date_of_service < %(d)s)",
                        {"p": e["patient_id"], "d": e["date_of_service"], "s": e["signed_at"]}).fetchall()


def _asks(get, visits) -> list[tuple]:
    """Questions about the medication list: (the medicine, how it was answered, its visit). Open ones of any visit, also after a "not done" sent them to the physicians; those of these visits that were closed too: the line may
    still be on the list although somebody wrote "yes, it is stopped"."""
    start = "Medication list: is it stopped? "
    rows = get("tasks", "task_id", "SELECT task_id, title, status, resolution, encounter_id FROM tasks WHERE patient_id = %(p)s AND kind = 'clinical' AND title LIKE ANY(%(t)s) AND (status = 'open' OR encounter_id = ANY(%(v)s)) "
               "ORDER BY status = 'open' DESC, created_at DESC", t=[start + "%", f"Not done: {start}%"], v=visits)
    return [(r["title"].split(start, 1)[1], (r["resolution"] or "closed") if r["status"] == "done" else None, r["encounter_id"]) for r in rows]


def _which(get, visits):
    """"Stop the purple drop": the task that asks which one, open, or closed with an answer while nothing was taken off the list since."""
    return next(iter(get("tasks", "task_id", "SELECT task_id, status, resolution FROM tasks t WHERE patient_id = %(p)s AND title LIKE '%%Medication list: which medication does the plan stop?' AND (status = 'open' OR status = 'done' "
                         "AND encounter_id = ANY(%(v)s) AND NOT EXISTS (SELECT 1 FROM medications m WHERE m.patient_id = t.patient_id AND m.stopped_at >= t.created_at)) ORDER BY status = 'open' DESC, created_at DESC LIMIT 1", v=visits)), None)


def _visit(conn, encounter_id):
    e = conn.execute("SELECT e.encounter_id, e.patient_id, e.date_of_service, e.status, e.signed_at, p.first_name, p.last_name, p.dob, p.language, p.needs_interpreter, u.full_name AS physician, c.name AS clinic, "
                     "c.address_line, c.city, c.state, c.zip, c.phone FROM encounters e JOIN patients p USING (patient_id, clinic_id) JOIN users u ON u.user_id = e.provider_id "
                     "JOIN clinics c ON c.clinic_id = e.clinic_id WHERE e.encounter_id = %s", (encounter_id,)).fetchone()
    if not e:
        raise HTTPException(404, "visit not found")
    if e["status"] not in ("signed", "billed"):
        raise HTTPException(409, "the take-home page is written when the visit is signed")
    return e


def compose(conn, e, shown=True) -> tuple[dict, list[str]]:
    """The page as it reads now, and what the person who prints it has to know (not on the paper). `shown`: somebody sees it, so what is read is logged as read."""
    eid, pid = e["encounter_id"], e["patient_id"]
    def get(table, key, q, **p):
        rows = conn.execute(q, {"e": eid, "p": pid, **p}).fetchall()
        return audit.read(conn, table, rows, key) if shown else rows
    notes = get("notes", "note_id", "SELECT note_id, kind, content, created_at::date AS day FROM notes WHERE encounter_id = %(e)s AND (kind = 'signed' OR kind = 'amendment' AND NOT content ?| ARRAY['billing_codes', 'glasses']) ORDER BY version")
    note = next(n for n in notes if n["kind"] == "signed")["content"]
    surname = letters._doctor_named_like(conn, e)
    say = lambda t: letters._words(t, surname)
    sentences = lambda *texts: [x for t in texts for x in letters._sentences(t)]
    planned_in = lambda c: sentences((c.get("findings") or {}).get("plan_text"), c.get("follow_up"))
    tell = []
    findings = note.get("findings") or {}
    newer = conn.execute("SELECT date_of_service, u.full_name AS physician FROM encounters JOIN users u ON u.user_id = provider_id WHERE patient_id = %s AND status IN ('signed', 'billed') AND (date_of_service, signed_at) > (%s, %s) ORDER BY date_of_service DESC, signed_at DESC LIMIT 1", (pid, e["date_of_service"], e["signed_at"])).fetchone()
    follow = newer and f"{_day(newer['date_of_service'])}, with {newer['physician']}{', your later visit that day' if newer['date_of_service'] == e['date_of_service'] else ''}"
    # the newest page also carries what was corrected since in the notes of earlier visits: it is the only one the patient follows
    late = [] if newer else get("notes", "note_id", "SELECT n.note_id, n.kind, n.content, n.created_at::date AS day, v.date_of_service AS visit FROM notes n JOIN encounters v USING (encounter_id, clinic_id) "
                                "WHERE v.patient_id = %(p)s AND v.encounter_id <> %(e)s AND n.kind = 'amendment' AND NOT n.content ?| ARRAY['billing_codes', 'glasses'] AND n.created_at > %(s)s ORDER BY n.created_at", s=e["signed_at"])
    # a correction that only sends or stops a letter is no news for the patient
    fixes = [{"day": _day(n["day"]) + (f", about your visit on {_day(n['visit'])}" if "visit" in n else ""), "text": say(n["content"].get("text"))} for n in [*notes, *late] if n["kind"] == "amendment"
             and not all(letters._correction(x) in ("ask", "refuse") for x in letters._sentences(n["content"].get("text")) or [""])]

    planned = planned_in(note)
    meds, other, missing, also, more, which = [], [], [], [], [], None
    if not newer:
        visits = _before(conn, e)
        signed_at, ids = {v["encounter_id"]: v["signed_at"] for v in visits}, [eid, *(v["encounter_id"] for v in visits)]
        said_before = get("notes", "note_id", "SELECT n.note_id, n.kind, n.content, n.encounter_id, n.created_at, v.date_of_service FROM notes n JOIN encounters v USING (encounter_id, clinic_id) WHERE v.patient_id = %(p)s AND v.encounter_id <> %(e)s "
                          "AND (n.kind = 'signed' AND n.encounter_id = ANY(%(v)s) OR n.kind = 'amendment' AND NOT n.content ?| ARRAY['billing_codes', 'glasses'] AND n.created_at <= %(s)s AND (n.encounter_id = ANY(%(v)s) OR n.created_at > %(since)s)) "
                          "ORDER BY v.date_of_service, n.created_at", v=ids[1:], s=e["signed_at"], since=min(signed_at.values(), default=e["signed_at"]))      # an older visit's note may have been corrected since the last one
        old = [(_day(n["date_of_service"]), signed_at[n["encounter_id"]] if n["kind"] == "signed" else n["created_at"], x) for n in said_before
               for x in (planned_in(n["content"]) if n["kind"] == "signed" else sentences(n["content"].get("text")))]
        lines = lambda c: {(m["name"], m.get("eye"), m.get("sig") or "") for m in c.get("medications") or []}
        days = {eid: lines(note), **{n["encounter_id"]: lines(n["content"]) for n in said_before if n["kind"] == "signed" and n["date_of_service"] == e["date_of_service"]}}
        everything = conn.execute("SELECT name, recorded_at FROM medications WHERE patient_id = %s", (pid,)).fetchall()
        rows = get("medications", "med_id", "SELECT *, EXISTS (SELECT 1 FROM visit_summaries s WHERE s.patient_id = medications.patient_id AND s.made_at BETWEEN recorded_at AND stopped_at) AS on_paper, (SELECT role = 'provider' FROM users WHERE user_id = stopped_by) AS by_doctor, recorded_at >= %(d)s::date::timestamptz AS that_day, recorded_at < %(s)s AS before, recorded_at::date AS recorded_on, stopped_at::date AS stopped_on, encounter_id IS NOT NULL OR EXISTS (SELECT 1 FROM notes n JOIN encounters v USING (encounter_id, clinic_id), "
                   "jsonb_path_query(n.content, '$.medications[*].name') x WHERE v.patient_id = medications.patient_id AND n.kind = 'signed' AND lower(x #>> '{}') = lower(medications.name)) AS ours FROM medications WHERE patient_id = %(p)s "
                   "AND (stopped_at IS NULL OR stopped_at >= least(%(d)s::date::timestamptz, %(s)s)) ORDER BY recorded_at, name, eye", d=e["date_of_service"], s=e["signed_at"])
        meds, other, missing = _medicines(rows, everything, e, days, planned, sentences(*(f["text"] for f in fixes)), (note.get("medication_list") or {}).get("kept") or [], old, _asks(get, ids))
        which = _which(get, ids)
        # a drug the plan or a correction names and no line has ("add to plan text only"): the page must not pass over it, whatever was meant
        said = [*planned, *(f["text"] for f in fixes)]
        drugs = lambda texts: frozenset().union(*map(_named, texts)) - (frozenset().union(*map(_named, treatments.heard(" ".join(texts)))) - _ALSO_DROPS)       # injected here, not used at home
        listed = frozenset().union(*(_named(x) for x in [m["name"] for m in meds] + other))
        also = sorted(drugs(said) - listed | drugs([x for _, _, x in old if not re.search(r"\bavoid|\ballerg", x, re.I)]) - listed - frozenset().union(*(_named(r["name"]) for r in everything)))
        # "cut the steroid drop to twice a day", "use it three times a day": which medicine is meant, the page cannot say
        names = " ".join([m["name"] for m in meds] + other).lower()
        more = [x for x in [*planned, *sentences(*(n["content"].get("text") for n in said_before if n["kind"] == "amendment"))] if _loose(x) and not any(o in names for o in cds.read(x).others) and not any(_about(x, m["name"]) for m in meds)]
    for m in meds:
        m["corrected"] = any(_about(f["text"], m["name"]) or _loose(f["text"]) for f in fixes)

    # by code and eye, for a diagnosis signed again keeps the line of its first visit; one ended before this visit was signed again since
    wrong = {(r["code"], r["eye"]) for r in get("problems", "problem_id", "SELECT problem_id, code, eye FROM problems p WHERE patient_id = %(p)s AND status = 'mistake' AND ended_at > %(s)s "
             "AND NOT EXISTS (SELECT 1 FROM problems q WHERE q.patient_id = p.patient_id AND q.status = 'active' AND q.code = p.code AND q.eye IS NOT DISTINCT FROM p.eye)", s=e["signed_at"])}
    try:
        official = coding.icd10(e["date_of_service"])
    except LookupError:                                                      # no official list covers that day: the words that were signed
        official = {}
    codes = [d for d in (note.get("billing") or {}).get("icd10_codes") or [] if (d["code"], d.get("eye")) not in wrong]
    done = get("treatments", "treatment_id", "SELECT treatment_id, name, eye, drug FROM treatments WHERE patient_id = %(p)s AND (encounter_id = %(e)s OR encounter_id IS NULL AND done_on = %(d)s) "
               "AND removed_at IS NULL ORDER BY recorded_at, name, eye", d=e["date_of_service"])      # taken off as wrong and entered again: that row has no visit
    visits = get("appointments", "appointment_id", "SELECT a.appointment_id, to_char(a.starts_at, 'FMDay, FMMonth FMDD, YYYY, FMHH12:MI AM') AS at, u.full_name AS physician FROM appointments a "
                 "JOIN users u ON u.user_id = a.provider_id WHERE a.patient_id = %(p)s AND a.status = 'scheduled' AND a.starts_at > now() ORDER BY a.starts_at LIMIT 6")
    due = get("recalls", "recall_id", "SELECT recall_id, due_on FROM recalls WHERE patient_id = %(p)s AND status = 'due' ORDER BY due_on LIMIT 6")
    orders = get("tasks", "task_id", "SELECT task_id, title, eye, urgent FROM tasks WHERE patient_id = %(p)s AND status = 'open' AND kind IN ('order', 'referral') ORDER BY urgent DESC, created_at, title")
    calls = get("tasks", "task_id", "SELECT task_id, title FROM tasks WHERE encounter_id = %(e)s AND status = 'open' AND kind = 'rx' ORDER BY title")
    today = db.today(conn)
    plan, back = say(findings.get("plan_text")), say(note.get("follow_up"))
    place = " ".join(x for x in (e["city"] and e["city"] + ",", e["state"], e["zip"]) if x)
    named = lambda t: t["title"] + (f", {EYES[t['eye']]}" if t["eye"] in EYES and not re.search(r"\b(?:right|left|both|O[DSU])\b", t["title"], re.I) else "")
    page = {"clinic": e["clinic"], "address": ", ".join(x for x in (e["address_line"], place) if x), "phone": e["phone"],
            "patient": f"{e['first_name']} {e['last_name']}", "dob": _day(e["dob"]), "visit": _day(e["date_of_service"]), "physician": e["physician"],
            "interpreter": (e["language"] or "language not on file") if e["needs_interpreter"] else None,
            "corrections": fixes, "medicines": meds, "other_medicines": other, "also_named": also, "more_in_plan": [say(x) for x in more], "which_stops": bool(which), "newer_visit": follow,
            "done": [{"name": t["name"] + (f", {EYES[t['eye']]}" if t["eye"] in EYES else ""), "drug": t["drug"]} for t in done],
            "diagnoses": list(dict.fromkeys(official.get(d["code"]) or d.get("description") or d["code"] for d in codes)),
            "plan": plain(plan) or None, "follow_up": plain(back) if back and back.lower() not in plan.lower() else None,
            "visits": [f"{v['at']}, with {v['physician']}" for v in visits],
            "to_book": [f"Not booked yet: please book a visit for about {_day(r['due_on'])}." if r["due_on"] >= today else f"Not booked yet: this visit was due on {_day(r['due_on'])}. Please book it now." for r in due],
            "orders": [("Soon: " if t["urgent"] else "") + named(t) for t in orders]}
    page["glasses"], about_glasses = glasses.sheet(conn, e, _day, today, shown)
    if newer:
        tell.append(f"There is a newer signed visit ({follow}). Its page has the medicines as they are now: give the patient that one.")
    if page["interpreter"]:
        tell.append(f"This patient needs an interpreter ({page['interpreter']}). The page is in English: go through it together with the interpreter.")
    if fixes:
        tell.append("The doctor's correction is printed word for word. Read it before you hand this over: if it is not meant for the patient, ask the physician first.")
    if which:
        tell.append("The plan stops a medicine that was not found on the list. " + (f"The question which one was closed with \u201c{which['resolution']}\u201d, and nothing was taken off the list: tell the patient, and write it on the paper."
                                                                                   if which["status"] == "done" else "Ask the physician which one before the patient leaves."))
    if also:
        tell.append(f"The doctor's plan, of this visit or the one before, speaks of {', '.join(also)}, but no such medicine was prescribed or is on the list. Ask the physician whether the patient should use it, and how.")
    if more:
        tell.append(f"The plan also says: \u201c{' '.join(x.rstrip('.') + '.' for x in more)}\u201d Make sure the patient knows which medicine is meant.")
    tell += missing
    if meds or other:
        tell += [f"{m['name']}: {told_meds.used(m)}. The page prints what the list says: ask the physician which is right, before the patient leaves." for m in rows if m["status"] == "active" and m["use_kind"] == "differently" and (m["name"], m["eye"], m["sig"] or "") not in days[eid]]
    if not newer and (open_ := get("tasks", "task_id", "SELECT task_id, title, detail, status, created_at FROM tasks WHERE patient_id = %(p)s AND status = 'open' AND title = ANY(%(t)s) ORDER BY created_at", t=[told_meds.TASK, told_meds.NOT_DONE])):
        tell += [f"Said about the medicines, and nobody has checked the list since: \u201c{x}\u201d The page follows the list. Ask the physician or the technician before the patient leaves." for _, x in told_meds.unchecked(open_)]
    if calls:
        tell.append("Not at the pharmacy yet: " + "; ".join(re.sub(r"^Prescription not sent electronically: (?:\(sending failed\) )?", "", t["title"]) for t in calls) + ". See the technician's tasks.")
    if due:
        tell.append("A return visit is not booked yet. Book it first, then print: the page will show the day and time.")
    tell += about_glasses
    if (page["glasses"] or {}).get("moved") and glasses.POWERS.search(f"{plan} {back} {fixes}"):
        tell.append("The glasses prescription was changed after the visit, and the doctor's words on the page still name glasses numbers. Show the patient that only the prescription sheet counts.")
    if re.search(r"\[[A-Z]{3,}\]", f"{plan} {back} {fixes}"):
        tell.append("A date, name or number is hidden in the doctor's words (in square brackets). Write it on the paper by hand.")
    if not e["phone"]:
        tell.append("The clinic's phone number is not on file, so the page does not say where to call. An administrator can add it under Balances.")
    return {**page, "version": hashlib.sha256(repr(page).encode()).hexdigest()[:16]}, tell


def _medical(page: dict, with_medicines: bool) -> tuple:
    """What a patient would do something wrong with if it were old. A visit that was booked since, the clinic's address, or the drug that was filled in are not worth a call."""
    return (page["corrections"], page["diagnoses"], [d["name"] for d in page["done"]], *([page["medicines"], page["which_stops"]] if with_medicines else []))


_ALSO_DROPS = {"triamcinolone", "dexamethasone", "vancomycin", "ceftazidime", "ganciclovir", "methotrexate"}      # injected into eyes, and prescribed for home as well

OUT_OF_DATE = "Take-home page is out of date: tell the patient"


def _alone(conn, patient_id) -> None:
    """One at a time for this patient's pages: printing one, and looking whether the printed one is still true."""
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('summary ' || %s, 0))", (str(patient_id),))


def look(clinic, user, patient_id, encounters=(), corrected=False, signed=None, glasses_of=()) -> None:
    """Something on the chart was corrected, added or stopped, and is saved: does the paper the patient has say otherwise? Then the front desk calls them. Runs right after the request, in a transaction of its own: a fault
    here must never undo a physician's correction, and its locks cannot close a circle with the claim's. A page printed at this moment is refused (it is out of date) or found here.
    `encounters`: visits whose own page may be wrong now; `corrected`: a note was; `signed`: the visit that was signed just now; `glasses_of`: visits whose glasses prescription may count again or no more."""
    try:
        with db.scoped(clinic, user) as conn:
            _alone(conn, patient_id)
            _look(conn, patient_id, {str(x) for x in encounters}, corrected, signed, {str(x) for x in glasses_of})
    except Exception as exc:
        log.error("take-home page not checked: %s", logsafe.error(exc))
        with db.scoped(clinic, user) as conn:
            if conn.execute("SELECT 1 FROM visit_summaries WHERE patient_id = %s LIMIT 1", (patient_id,)).fetchone():
                _desk(conn, patient_id, signed or next(iter(encounters), None), "The chart was changed after a page had been printed, and the page could not be checked. Open it, compare it with the paper the patient has, and tell them what is different.")
    from . import papers      # late: main reads this module first
    papers.look(clinic, user, patient_id)      # and is what an insurer was given still true?


def _look(conn, patient_id, encounters, corrected, signed, glasses_of=frozenset()) -> None:
    newest = conn.execute(_NEWEST, (patient_id,)).fetchone()
    # what the patient holds in their hands: the last page that had a list of medicines (None: only one of an older visit, printed after the newer one)
    had = conn.execute("SELECT s.content, e.date_of_service FROM visit_summaries s JOIN encounters e USING (encounter_id, clinic_id) WHERE s.patient_id = %s AND s.content->>'newer_visit' IS NULL ORDER BY s.made_at DESC LIMIT 1",
                       (patient_id,)).fetchone()
    if not newest or not conn.execute("SELECT 1 FROM visit_summaries WHERE patient_id = %s LIMIT 1", (patient_id,)).fetchone():
        return
    if not (corrected or signed) and conn.execute("SELECT 1 FROM encounters WHERE patient_id = %s AND status IN ('queued', 'in-progress') AND date_of_service = current_date", (patient_id,)).fetchone():
        return                                                               # here today: they go home with a new page. If that visit is cancelled, this is asked again
    newest = str(newest["encounter_id"])
    as_used = lambda page: {(m["name"], m["eye"], m["how"], m["status"] == "Stop") for m in page["medicines"]}
    pages = []                                                               # one call to the patient is enough, whatever else it changes; but glasses stand on the page of their own visit
    for eid in [newest, *sorted(encounters - {newest}), *sorted(glasses_of - encounters - {newest})]:
        was = conn.execute("SELECT content FROM visit_summaries WHERE encounter_id = %s ORDER BY made_at DESC LIMIT 1", (eid,)).fetchone()      # what was printed, or what the desk was told since
        visit = _visit(conn, eid)
        now, _ = compose(conn, visit, shown=False)
        if was:
            both = not now["newer_visit"] and not was["content"]["newer_visit"]
            news = not pages and (eid == newest or eid in encounters) and _medical(now, both) != _medical(was["content"], both) or glasses.news(glasses.pages(conn, visit), now["glasses"])
        else:                                                                # nobody printed the newest page: the patient still follows the one before
            news = not pages and eid == newest and bool(had) and (corrected and bool(now["corrections"]) or any((m["was"] or "").endswith("after this visit") for m in now["medicines"])
                                      or str(signed) == newest and had["date_of_service"] == _visit(conn, eid)["date_of_service"] and as_used(now) != as_used(had["content"])) or glasses.news(glasses.pages(conn, visit), now["glasses"])
        if news:
            conn.execute("INSERT INTO visit_summaries (clinic_id, patient_id, encounter_id, kind, content, made_by) VALUES (current_clinic(), %s, %s, 'told', %s, current_app_user())", (patient_id, eid, Jsonb(now)))
            pages.append((eid, now["visit"]))
    if pages:
        days = " and the page of the visit on ".join(day for _, day in pages)
        _desk(conn, patient_id, pages[-1][0], f"The patient has a printed page at home. Since then a note was corrected, or a medicine or the glasses prescription was changed. Open the page of the visit on {days}, tell the patient what is "
                                              "different and give or mail it to them. Close with how they were told.", days)


def _desk(conn, patient_id, encounter_id, detail, days=None) -> None:
    """One task per patient, however many pages and changes."""
    if not conn.execute("UPDATE tasks SET encounter_id = coalesce(%s, encounter_id), detail = concat_ws(E'\n', detail, 'Changed again on ' || current_date || coalesce(': open the page of the visit on ' || %s, '') || '.') WHERE patient_id = %s AND title = %s AND status = 'open' RETURNING 1", (encounter_id, days, patient_id, OUT_OF_DATE)).fetchone():
        _task(conn, patient_id, encounter_id, "clinical", OUT_OF_DATE, None, "frontdesk", detail=detail)


@app.get("/encounters/{encounter_id}/summary", dependencies=[Depends(auth.require_role(*FRONT))])
def get_summary(encounter_id: UUID, conn=conn_for):
    e = _visit(conn, encounter_id)
    audit.read(conn, "patients", [e], "patient_id")
    audit.read(conn, "encounters", [e], "encounter_id")
    page, tell = compose(conn, e)
    last = conn.execute("SELECT s.summary_id, s.content, s.made_at::date AS day, u.full_name AS by FROM visit_summaries s JOIN users u ON u.user_id = s.made_by WHERE s.encounter_id = %s AND s.kind = 'printed' "
                        "ORDER BY s.made_at DESC LIMIT 1", (encounter_id,)).fetchone()
    audit.read(conn, "visit_summaries", [last] if last else [], "summary_id")
    both = last and not page["newer_visit"] and not last["content"]["newer_visit"]
    said = glasses.pages(conn, e)                                            # against the paper alone, and against the paper after a "do not use it": the same numbers printed again are news then
    changed = any(glasses.news([r for r in said if r["kind"] == "printed" or stopped and (r["g"] or {}).get("state") == "withdrawn"], page["glasses"]) for stopped in (False, True))
    return {"encounter_id": encounter_id, "patient_id": e["patient_id"], "content": page, "tell": tell,
            "printed": last and {"on": _day(last["day"]), "by": last["by"], "out_of_date": _medical(page, both) != _medical(last["content"], both) or changed}}


class Printed(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str = Field(max_length=16)   # content.version of the page on the screen


@app.post("/encounters/{encounter_id}/summary/printed", status_code=201)
def summary_printed(encounter_id: UUID, body: Printed, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """Just before the printer: keeps what the patient gets. Refused when the page on the screen is not the page any more."""
    e = _visit(conn, encounter_id)
    _alone(conn, e["patient_id"])
    page, _ = compose(conn, e)
    if page["version"] != body.version:
        raise HTTPException(409, "This page has changed since it was opened. Look at it again, then print.")
    conn.execute("INSERT INTO visit_summaries (clinic_id, patient_id, encounter_id, kind, content, made_by) VALUES (current_clinic(), %s, %s, 'printed', %s, %s)", (e["patient_id"], encounter_id, Jsonb(page), user["sub"]))
    return {"status": "printed"}


# ---------- the clinic's own name, address and phone ----------

DETAILS = "name, address_line, city, state, zip, phone"


class Details(BaseModel):
    """As it goes on the take-home page, on letters and (name and address) on insurance claims. Only what was changed is sent: two administrators do not undo each other."""
    model_config = ConfigDict(extra="forbid")
    name: required_text(2, 60) = None
    address_line: required_text(3, 55) = None      # the longest an 837 claim takes
    city: required_text(2, 30) = None
    state: required_text(1, 2) = None
    zip: required_text(1, 10) = None
    phone: required_text(1, 40) = None

    @field_validator("name", "address_line", "city")
    @classmethod
    def _plain(cls, v):
        v = v.replace("\u2019", "'").replace("\u2018", "'").replace("\u2013", "-")      # a tablet types these by itself
        if not re.fullmatch(r"[ -~]+", v) or re.search(r"[*~:^]", v) or not re.search(r"[A-Za-z]", v):
            raise ValueError("insurance claims take plain letters, digits and signs like . , ' - & # only")
        return v

    @field_validator("state")
    @classmethod
    def _state(cls, v):
        if not re.fullmatch(r"[A-Za-z]{2}", v):
            raise ValueError("write the state as two letters, like TX")
        return v.upper()

    @field_validator("zip")
    @classmethod
    def _zip(cls, v):
        if not re.fullmatch(r"[0-9]{5}(?:-[0-9]{4})?", v):
            raise ValueError("write the ZIP code as 75201 or 75201-1234")
        return v

    @field_validator("phone")
    @classmethod
    def _phone(cls, v):
        m = re.fullmatch(r"(?:\+?1[ .-]?)?\(?([2-9][0-9]{2})\)?[ .-]*([0-9]{3})[ .-]*([0-9]{4})(?:,? *(?:ext\.?|x) *([0-9]{1,6}))?", v, re.I)
        if not m:
            raise ValueError("write the phone number with its area code, like (214) 555-0100")
        return f"({m[1]}) {m[2]}-{m[3]}" + (f" ext. {m[4]}" if m[4] else "")


@app.get("/clinic/details", dependencies=[Depends(auth.current_user)])
def clinic_details(conn=conn_for):
    return conn.execute(f"SELECT {DETAILS} FROM clinics WHERE clinic_id = current_clinic()").fetchone()


@app.patch("/clinic/details", dependencies=[Depends(auth.require_role("admin"))])
def set_clinic_details(body: Details, conn=conn_for):
    new = body.model_dump(exclude_unset=True)
    if not new:
        raise HTTPException(422, "nothing was changed")
    old = conn.execute(f"SELECT clinic_id, {DETAILS} FROM clinics WHERE clinic_id = current_clinic() FOR NO KEY UPDATE").fetchone()
    now = conn.execute(f"UPDATE clinics SET {', '.join(f'{k} = %({k})s' for k in new)} WHERE clinic_id = current_clinic() RETURNING {DETAILS}", new).fetchone()      # the names are the model's own
    audit.event(conn, "ADMIN", "clinics", old["clinic_id"], {k: [old[k], now[k]] for k in new if old[k] != now[k]})
    return now
