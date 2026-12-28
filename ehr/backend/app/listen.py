"""The visit assistant listens along: what was said a moment ago, against what is on file about THIS patient. While the patient is still in the chair.

It is asked after every finished sentence (POST /encounters/{id}/listen) and answers with facts, mostly none. Each fact holds what was said and what is on
file, with its day. The rules:
- It never says which of the two is wrong, never advises, writes nothing and holds nothing up. The checks before signing stay as they are.
- It never calls a paid model: the dictation is read by the offline reader (scribe.offline), and nothing of that reading is kept.
- A wrong alarm costs more here than a missed one: the physician is at the slit lamp. So words count only when every one of them is understood (whole
  forms, below); another clinic, somebody else, a doubt, a correction or an unknown word means silence, and only clear differences count.
- A line must go when the physician corrects what stands on the screen: once there is a note, only the note is read.
Where the facts come from: each_eye.today (right and left mixed up), drug_check.visit (a label rules a drug out), and here: allergies denied, the last
pressure, the last injection, "never treated", and a drug that was stopped before because of a problem.
"""
import datetime as dt
import hashlib
import logging
import re
from dataclasses import dataclass, field
from uuid import UUID

from fastapi import Depends
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, before_leaving, cds, deid, diagnoses, diagnosis_search, drug_check, each_eye, join_charts, logsafe, own_words, said_risks, scribe, treatments
from . import scribe_review as sr
from .told import MOST, Sentence
from .treatments import DRUGS, Detail
from .main import _latest_draft, _own_open_encounter, _plan_words, app, chart_lists, conn_for, said_today, scribe_input

log = logging.getLogger("aetheris.listen")
I = re.I
EYES = {"OD": "Right eye", "OS": "Left eye"}


@dataclass(frozen=True)
class Chart:
    """What is on file from before this visit. pressures: eye -> (value, day), the newest; given: {"code", "name", "eye", "on", "drug"}; stopped: medication rows."""
    day: dt.date
    allergies: list = field(default_factory=list)
    pressures: dict = field(default_factory=dict)
    given: list = field(default_factory=list)
    stopped: list = field(default_factory=list)
    unsigned: bool = False                                     # there is a visit in between that is not signed yet


def _q(words) -> str:
    w = " ".join(str(words).split()).strip(" ,;.")
    return f'"{w[:109] + "…" if len(w) > 110 else w}"'


def _fact(about: str, said: str, file: str, on=None, key: str | None = None) -> dict:
    """about: the eye and the thing; said: today's words; file: what the chart says; on: its day. The id leaves today's words out (key: what stays the same while a drug's name grows):
    a line that was put away stays away while the sentence goes on. A number said today is in it: "Seen" is kept for the visit (assistant_kept.py), and another number is news."""
    return {"id": hashlib.sha256("\x1f".join((about, key or file, str(on))).encode()).hexdigest()[:16], "about": about, "said": said, "file": file, "on": str(on) if on else None}


# ---------- what was said about the past ----------
# Lists of wordings that must NOT raise a line were walked past by a reviewer 156 times in 768 sentences ("Pressures were 17 and 15 today, better than at the last visit."). So it is
# the other way round: a part of a sentence is compared only when EVERY word of it is one of these forms. To notice more, add a whole form here; never loosen one.

# somebody else's measurement, or one nobody is sure of: it may well differ from ours, and so may the sentence behind it
ELSEWHERE = re.compile(r"\b(?:outside|elsewhere|another|other|referr\w+|dr\.?|doctor|clinic|hospital|urgent care|emergency|records?|optometrist|home|per|reports?|reported|says?|said|states?|claims?|thinks?|believes?|"
                       r"unsure|not sure|maybe|perhaps|possibly|mother|mom|father|dad|parents?|brother|sister|siblings?|family|wife|husband|spouse|partner|son|daughter|twin|aunt|uncle|cousin|nephew|niece|grand\w+|neighbou?r|friend|boyfriend|girlfriend|roommate|caregiver|co-?worker|if|when)\b", I)
_MEANT = re.compile(rf"{sr.CORRECTION.pattern}|\b(?:my mistake|my bad|excuse me|scratch|strike|oops|misspoke|i misread|meant|wrong|not (?:the )?(?:right|left|od|os)|other eye|instead|never mind|forget (?:that|it)|take that back|let me|(?:cancel|delete|ignore|erase|disregard|undo|remove) (?:that|this|it|the last)|second thought|(?:make|change) (?:it|that|this|them)|change to|the (?:left|right) (?:one|eye) (?:only|instead))\b|^\W*(?:disregard|oh|hmm|only)\b|^\W*(?:that|this|it(?!(?: has|\'s) been)|those|these|which|except|but|well(?=\W*,|\W+(?:no|it|that|the|actually))|hold on|(?:no|nope)(?=\W*$|,|\W+(?:wait|sorry|that|the|it|right|left|od|os|\d+|one|two|three|four|five|six|seven|eight|nine|ten)\b))(?!\w)|\bshould (?:say|be|have)\b", I)
# goes on about the same thing and takes nothing back
_IT_IS = re.compile(r"\W*(?:it|this|that)(?:'s| is| has been| remains) (?:not )?(?:now )?(?:stable|unchanged|mild|moderate|(?:visually )?significant|asymptomatic|well[- ]controlled|improving|improved|worse|better|new|old|chronic)\W*", I)
# the physician says that the disease is in the other eye now
_MOVED = re.compile(r"\b(?:switched|spread|moved|now (?:also )?(?:in|on) the (?:right|left|other|fellow)|(?:other|fellow|second) eye)\b", I)
# both eyes were exchanged all along: then nothing said before it counts
_ALL_BACK = re.compile(r"\b(?:backwards?|reverse[ds]?|swap(?:ped)?|switch(?:ed)? (?:the|those|that|them|it|sides|eyes)|mix(?:ed)? (?:up|those|them|that|the|it)|other way (?:a)?round|exchanged?)\b", I)
# Words about the past are compared only when the sentences beside them are plainly something else: "Last pressure was 26 right eye. Before the tube was placed." is not about the last visit. So the next sentence
# must open with a topic of its own, and the one before with that or with the patient ("On Ozempic once a week. Last injection was 3 days ago."). Add topics here, never "she" or "the" to the next one.
_TOPIC = (r"(?:lids?|lashes|conjunctiva\w*|sclera|cornea\w*|anterior|a/?c|iris|irides|pupils?|lens(?:es)?|vitreous|discs?|nerves?|optic|cups?|c/d|macula\w*|foveal?|vessels|periphery|retinas?|fundus|extraocular|eoms?|motility|confrontation|visual|vision|va|acuity|"
          r"pressures?|iops?|tensions?|intraocular|tonometry|refraction|oct|octs|hvf|gonio\w*|photos?|slit|external|exam|dilat\w*|assessment|impression|diagnos[ie]s|plan|return|follow|rtc|recheck|continue|start|stop|refill|schedule|refer|order|"
          r"no (?:new|flashes|floaters|pain|changes?|distortion|known|drug|medication|allerg\w*|complaints?|prior|previous|history)|nkda|denies|allerg\w*|medic\w+|last|never|here|discussed|counsel\w*|consent|tolerated|proceed|observe|monitor|recommend\w*|advised?|explained|prescribe|use|add|give|stable|doing well|20/\d+)")
_LEAD = r"\W*(?:(?:the|today|now|on|then|and|her|his|right|left|both|od|os|ou|eyes?|in|of)\W+)*"
_NEXT = re.compile(rf"{_LEAD}{_TOPIC}\b", I)
_BEFORE = re.compile(rf"{_LEAD}(?:{_TOPIC}|patient|pt|she|he|\d+[- ](?:year|yo|y/o)|returns?|established|routine|annual|known|history of|follow\w*|wet|dry|status|post|blurr\w+|diabetic\w*|cataracts?|pseudophakia|glaucoma|suspects?|poag|n?pdr|dme|c?n?v?amd|macular|drusen|dry eyes?|blepharitis|conjunctivitis|uveitis|iritis|keratitis|corneal|ulcer|epiretinal|b?c?rvo|b?c?rao|pvd|ptosis|amblyopia|strabismus|myopia|hyperopia|astigmatism|presbyopia|keratoconus|primary|moderate|mild|severe|exudative|nonexudative)\b", I)
# an injection, operation or laser that need not be one of the eye
_BODY = re.compile(r"\b(?:lids?|eyelids?|brows?|botox|lasik|prk|cosmetic|skin|chalazi\w+|sty\w*|ptosis|droop\w*|blepharo\w*|lesions?|insulin|ozempic|wegovy|mounjaro|trulicity|victoza|semaglutide|humira|adalimumab|enbrel|dupixent|prolia|stelara|cosentyx|skyrizi|repatha|aimovig|epogen|procrit|heparin|lovenox|"
                   r"b-?12|testosterone|depo\w*|vaccin\w*|booster|flu|shingles|tetanus|allergy shots?|dialysis|migraines?|knees?|shoulders?|hips?|backs?|spine|joints?|arms?|thigh|stomach|belly|buttock|cortisone|kenalog|steroid|weekly|once a (?:week|month)|dent\w+|heart|gallbladder|appendi\w+)\b", I)
EYE = r"(?:(?:(?:in|of|for|on) )?(?:(?:the|her|his) )?(?:right|left|both)(?: eyes?)?|(?:in )?(?:od|os|ou))"
_WHO = r"(?:(?:patient|pt|she|he|they) )?"
_ONLY_EYE = re.compile(rf"\W*{EYE}(?: one)?(?: that is| only)?\W*", I)
_NUMBER = {w: i for i, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), 1)} | {"a couple of": 2, "a": 1}
_LONG = rf"(?:(?:about|around|approximately|roughly|almost|now) )?(?P<n>\d{{1,3}}|{'|'.join(_NUMBER)}) (?P<unit>day|week|month|year)s?"
_DRUG = rf"(?:{'|'.join(rx.pattern for rx, _ in DRUGS)})"
_SHOT = rf"(?:(?:(?:intra-?vitreal |eye )?(?P<shot>injection|shot))|(?P<drug>{_DRUG})(?: injection| shot)?)"
_AT = rf"(?:{EYE}:? (?:has |is )?)?"
_AGO = re.compile(rf"(?:{_WHO}(?:had|received|got) )?(?:(?:the|his|her) )?(?:last|most recent) {_SHOT}(?: {EYE})?(?: (?:was|were))?(?: (?:given|done))?(?: (?:with|of) (?P<with>{_DRUG}))? {_LONG} ago(?: {EYE})?", I)
_SINCE = re.compile(rf"(?:it(?: has|'s) been |{_WHO}(?:is |are ))?{_LONG} (?:since|out from) (?:(?:the|his|her) )?(?:last|most recent) {_SHOT}(?: {EYE})?", I)
_WITH = re.compile(rf"(?:(?:the|his|her) )?(?:last|most recent) (?:intra-?vitreal |eye )?(?:injection|shot)(?: {EYE})? was (?:with )?(?P<drug>{_DRUG})(?: {EYE})?", I)
_P = r"(?:intra-?ocular |eye )?(?:pressures?|iops?|tensions?)"
_FILL = r"(?:\s|,|\d{1,2}(?:\.0)?(?![\d/.])|was\b|were\b|is\b|of\b|at\b|in\b|on\b|the\b|her\b|his\b|right\b|left\b|both\b|eyes?\b|od\b|os\b|ou\b|and\b|by\b|with\b|applanation\b|goldmann\b|tono-?pen\b|i-?care\b|mm ?hg\b|mm\b|hg\b)*"
_LAST_IOP = re.compile(rf"(?:(?:the|her|his) )?last (?:visit'?s? |time'?s? )?{_P}\b(?P<a>{_FILL})|(?:(?:the|her|his) )?{_P} (?:was |were )(?P<b>{_FILL}) ?(?:at|on) (?:(?:the|her|his) )?last (?:visit|time|exam)|"
                       rf"(?:(?:the|her|his) )?{_P} (?:at (?:the )?)?last (?:visit|time|exam)\b(?P<c>{_FILL})|(?:at (?:the )?)?last (?:visit|time|exam),? (?:(?:the|her|his) )?{_P}\b(?P<d>{_FILL})|"
                       rf"(?:(?:the|her|his) )?{_P} (?:was |were )(?P<e>{_FILL})(?<=[a-z\d]) ?last (?:visit|time|exam)", I)
_NOW = re.compile(r",? (?:and )?(?:today|now)\b", I)
_AGAIN_TODAY = re.compile(rf"(?=.*{_P}\b).*\b(?:re-?check\w*|repeat\w*|again|post|after|arrival|given|gave|now|dilat\w+|times|twice)\b", I)
_KNOWN = {  # what was never done -> the treatments that speak against it
    r"(?:intra-?vitreal |eye |intra-?ocular )?(?:injections?|shots?)": lambda g: g["code"] == "67028" or not g["code"] and re.search(r"intra-?vitreal", g["name"], I),
    r"(?:eye |ocular )?lasers?(?: treatments?| surgery)?": lambda g: re.search(r"laser|yag|iridotomy|trabeculoplasty|photocoag|capsulotomy|retinopathy treatment", g["name"], I),
    r"slt|selective laser trabeculoplasty|(?:laser )?trabeculoplasty": lambda g: g["code"] == "65855" or re.search(r"trabeculoplasty|\bslt\b", g["name"], I),
    r"prp|pan-?retinal photocoagulation|pan-?retinal laser": lambda g: g["code"] == "67228" or re.search(r"pan-?retinal|\bprp\b", g["name"], I),
    r"lpi|laser (?:peripheral )?iridotomy": lambda g: g["code"] == "66761" or re.search(r"iridotomy|\blpi\b", g["name"], I),
    r"yag(?: laser)?(?: capsulotomy)?|(?:laser )?capsulotomy": lambda g: g["code"] == "66821" or re.search(r"capsulotomy", g["name"], I),
    r"cataract (?:surgery|surgeries|extraction|operation)": each_eye._cataract,
    r"glaucoma (?:surgery|surgeries|operations?)": lambda g: each_eye.GLAUCOMA_SURGERY.search(f"{g['code'] or ''} {g['name']}"),
    r"(?:eye |ocular |intra-?ocular )?(?:surgery|surgeries|operations?)": lambda g: each_eye._cataract(g) or re.search(r"vitrectomy|trabeculectomy|shunt|kerato(?:plasty)|scleral buckle", g["name"], I)}
_WHAT = "|".join(f"(?P<k{i}>{w})" for i, w in enumerate(_KNOWN))
_NEVER = re.compile(rf"{_AT}{_WHO}(?:(?:has |have |had )?never (?:had|received|been given|gotten)|(?:has|have) not (?:had|received)|ha(?:s|ve)n't (?:had|received)) (?:an? |any )?(?:{_WHAT})(?: before| in the past)?(?: {EYE})?(?: before| in the past)?|"
                    rf"{_AT}{_WHO}(?:has |have |had |there (?:is|are|was|were) )?(?:no|denies(?: any)?) (?:prior|previous|past|earlier|history of|hx of|prior history of) (?:{_WHAT.replace('<k', '<h')})(?: {EYE})?|"
                    rf"(?:no|denies(?: any)?) (?:{_WHAT.replace('<k', '<j')}) (?:before|in the past)|{_AT}(?:{_WHO}is )?(?P<naive>treatment[- ]na[iï]ve)(?: (?:wet amd|wet macular degeneration|pdr|dme|crvo|brvo|diabetic macular edema|eye))?(?: {EYE})?", I)
_DRUGS = r"(?:drugs?|medications?|medicines?|meds?)"
_NO_ALLERGY = re.compile(rf"{_WHO}(?:(?:is|has|have|with|allergies?:?|and) )*(?:(?P<drugs>nkd?a|(?:no|denies(?: any)?|without) (?:known )?{_DRUGS}(?: (?:or|and) food)? allerg(?:y|ies)|(?:(?:no|denies(?: any)?) (?:known )?allerg(?:y|ies)|not allergic) to (?:any )?{_DRUGS})|"
                         r"(?P<all>(?:no|denies(?: any)?|without) (?:known )?allerg(?:y|ies)|(?:not )?allergic to (?:anything|nothing)|allerg(?:y|ies)(?: are| is|:)? none)|(?:(?:no|denies(?: an| any)?) (?:known )?allerg(?:y|ies)|not allergic) to (?P<to>[a-z][a-z -]{2,40})|(?:no|denies(?: any)?) (?!true )(?P<of>[a-z][a-z-]{2,20}(?: [a-z][a-z-]{2,20})?) allerg(?:y|ies))", I)
_REACTS = re.compile(r"allerg\w*|anaphyla\w*|\bhives\b|\brash\w*|\bswell\w* (?:with|from|after|to)\b|\breact(?:s|ed|ions?)\b|\bintoleran\w+|\bsensitiv\w+ to\b|\btolerat\w+|\b(?:except|only|besides|apart from|other than|aside from|gives? (?:her|him))\b|\bnkd?a\b", I)
# why a drug was stopped that matters when it is wanted again; a finished course, or a trouble that has passed, does not
_PROBLEM = re.compile(r"\b(?:allerg\w*|burn\w*|sting\w*|redness|red\b|irritat\w*|itch\w*|rash|swell\w*|swollen|hives|pain\w*|headaches?|dizz\w*|faint\w*|fatigue|tired\w*|asthma|wheez\w*|breath\w*|cough|slow (?:pulse|heart\w*)|bradycardia|"
                      r"not (?:tolerat\w+|work\w*|help\w*|effective|low\w+)|(?:did|does|do)(?:n't| not) (?:tolerate|work|help|lower|respond)|intoleran\w*|could(?:n't| not) tolerate|poorly tolerated|ineffective|no (?:effect|response)|non-?respon\w+|fail\w*|"
                      r"(?:iop|pressure) (?:did(?:n't| not)|never) (?:go|come|went) down|side effects?|reactions?|steroid respon\w+|pressure (?:rise|spike|went up|rose|increase)|(?:raised|high|higher) (?:iop|pressure)|cost\w*|expensive|afford\w*|not covered|dark\w* (?:iris|skin|lids?))\b", I)
# every other word of the reason must be one of these: "for pain after surgery only", "headache was from sinuses" and "swelling went down" are no trouble with the drop
_OF_THE_DROP = set("a an the and or with from of to due because made caused causing causes cause eye eyes right left both od os ou drop drops severe bad badly very too much really patient pt she he her him his had has got felt was were is it by while taking using on in this med medication drug some mild "
                   "moderate significant persistent bad lid lids skin iris short shortness each every use attack attacks intense constant terrible awful low went up for".split()) - {"for"}


def _of_the_body(text: str) -> bool:
    """Is anything said about lids, skin, insulin, a knee ...? "Lids normal." is the exam."""
    return any(_BODY.search(re.sub(rf"^{_LEAD}(?:eye)?lids?\b", " ", text[a:b], flags=I)) for a, b in sr.sentences(text))


def _trouble(why: str) -> bool:
    return bool(_PROBLEM.search(why)) and set(re.findall(r"[a-z']+", _PROBLEM.sub(" ", why).lower())) <= _OF_THE_DROP


def _eyes(words: str) -> set[str]:
    found = sr.sides(words)
    return {"OD", "OS"} if "OU" in found else {e for e in found if e in EYES}


def _in(words: str) -> str:
    return {"OD": ", right eye", "OS": ", left eye", "OU": ", both eyes"}.get(words, "")


def settled(text: str, unfinished: bool = False) -> list[str]:
    """The sentences that stand. One that corrects itself is left out, and so are the two before a sentence that takes something back: nobody can tell here what is meant now."""
    spans = [" ".join(text[a:b].split()) for a, b in sr.sentences(text)]
    if unfinished and spans and spans[-1][-1:] not in tuple(".!?"):
        spans.pop()                                            # "Cataract surgery OS, YAG", and the words go on
    out = [s.strip(" .;,") for s in spans]
    out = [s if len(s) < 600 and raw[-1:] != "?" else "" for s, raw in zip(out, spans)]             # longer is no sentence: speech without a full stop
    back = {j for i, s in enumerate(out) if _MEANT.search(s) and not _IT_IS.fullmatch(s) for j in (i - 2, i - 1, i)} | {j for i, s in enumerate(out) if _ONLY_EYE.fullmatch(s) for j in (i - 1, i)}
    back |= {j for i, s in enumerate(out) if _ALL_BACK.search(s) for j in range(i + 1)}
    return ["" if i in back else s for i, s in enumerate(out)]


# "Follow-up after the tube was 14.", "Pressure after the tube 14.": still about the old value
_AFTER_CARE = re.compile(r"\b(?:after|since|before|following) (?:the |her |his |that )?(?:tube|surgery|operation|laser|injections?|shots?|shunt|trab\w*|slt|procedure|stents?|drops?|diamox)\b", I)


def _alone(said: list[str], i: int) -> bool:
    """Is sentence i about this patient, and are the ones beside it plainly about something else?"""
    before, after = said[i - 1] if i else "", said[i + 1] if i + 1 < len(said) else ""
    return bool(said[i]) and not ELSEWHERE.search(said[i]) and not ELSEWHERE.search(before) and (not i or bool(_BEFORE.match(before))) and (not after or bool(_NEXT.match(after)) and not _AFTER_CARE.search(after))


# something is said about it once more, further on: whatever it is, the first sentence alone is not what was meant
_IN_FACT = r"in fact|actually|"
_LATER_ALLERGY = re.compile(rf"\b(?:{_IN_FACT}problem for)\b", I)
_LATER_IOP = re.compile(rf"\b(?:{_IN_FACT}last (?:one|time|pressure|iop))\b", I)
_LATER_CARE = re.compile(rf"\b(?:{_IN_FACT}last (?:one|time|injection|shot)|(?:has |have )?had .*(?:injections?|shots?|laser|surgery|times|one|two|three|four|five|six))\b", I)


def _parts(said: list[str], later: re.Pattern):
    """(the part of a sentence between two commas, the rest of it, the eyes it is about: its own, else those named just before; None when nobody said). "Right eye has new edema. Treatment naive." is about the right eye."""
    for i, s in enumerate(said):
        if not _alone(said, i) or any(later.search(x) for x in said[i + 1:]):
            continue
        s = re.sub(rf"^((?:for |in |on )?{EYE}),\s*", r"\1 ", re.sub(rf"(?<=\w),\s*(?={EYE}\s*(?:,|$))", " ", s, flags=I), flags=I)
        parts = re.split(r"\s*,\s*", s)
        for k, p in enumerate(parts):
            named = sr.sides(p) or sr.sides(", ".join(parts[:k])) or sr.sides(said[i - 1] if i else "")
            yield p, ", ".join(parts[:k] + parts[k + 1:]), None if "OU" in named or not named else {e for e in named if e in EYES}, bool(sr.sides(s))


def allergies(text: str, chart: Chart, unfinished: bool = False) -> list[dict]:
    for p, _, _, _ in _parts(settled(text, unfinished), _LATER_ALLERGY) if chart.allergies else ():
        m = _NO_ALLERGY.fullmatch(p)
        if not m:
            continue
        rest = re.sub(re.escape(p), " ", text, flags=I)
        if _REACTS.search(re.sub(rf"\b(?:{_WHO}(?:has )?(?:nkd?a|no (?:known )?(?:drug )?allergies))\b", " ", rest, flags=I)):
            continue                                            # more is said about allergies somewhere: "Allergic to penicillin.", "Codeine allergy, otherwise NKDA."
        is_drug = lambda a: bool(cds.read(a["substance"]).ingredients or cds.read(a["substance"]).families)      # noqa: E731
        if m["to"] or m["of"]:
            what = (m["to"] or m["of"]).lower()
            r = cds.read(what)
            listed = [a for a in chart.allergies if (x := cds.read(a["substance"])) and (r.ingredients & x.ingredients or r.families & x.families or a["substance"].lower() == what)]
        else:
            listed = [a for a in chart.allergies if m["all"] or is_drug(a)]
        if listed and not any(re.search(rf"\b{re.escape(a['substance'])}\b", rest, I) for a in listed):
            return [_fact("Allergies", _q(p), ", ".join(a["substance"] + (f" ({a['reaction']})" if a.get("reaction") else "") for a in listed[:4]) + (f" and {len(listed) - 4} more" if len(listed) > 4 else ""))]
    return []


def last_pressure(text: str, chart: Chart, unfinished: bool = False) -> list[dict]:
    """"Last pressure was 18 in the right eye": 3 or more away from what was measured here at the last signed visit. Of several such sentences the last one counts."""
    out = []
    said = settled(text, unfinished)
    for i, s in enumerate(said) if chart.pressures else ():
        words, *today = _NOW.split(s)
        if today and not re.search(r"\d", " ".join(today)) or i and _AGAIN_TODAY.search(said[i - 1]):
            continue                                           # "Last pressure was 17 right eye today.", "Pressure 28, repeated twice. Last pressure 19.": the last one of today
        m = _LAST_IOP.fullmatch(words.strip(" ,"))
        if not m or not _alone(said, i) or any(_LATER_IOP.search(x) for x in said[i + 1:]):
            continue
        words = next(m[k] for k in "abcde" if m[k] is not None)
        nums = list(re.finditer(r"\d{1,2}", words))
        if not nums or len(nums) > 2 or any(int(n.group()) < 3 for n in nums):
            continue
        got, free = sr._pressures(words, nums)
        if len(nums) == 2 and (after := [e for t in re.findall(r"\b(?:right|left|od|os)\b", words[nums[1].end():], I) for e in sr.sides(t)]) and not sr.sides(words[:nums[1].start()]) and sorted(after) == ["OD", "OS"]:
            got, free = {e: [float(n.group())] for e, n in zip(after, nums)}, []        # "21 and 14, left and right"
        side = _eyes(s)
        if free and len(side) == 1 and not any(got.values()) and len(free) == 1:
            got[next(iter(side))], free = free, []
        out = []
        for e in EYES:
            if len(got[e]) == 1 and e in chart.pressures and abs(got[e][0] - chart.pressures[e][0]) >= 3:
                out.append(_fact(f"{EYES[e]}, last pressure", _q(s), f"{chart.pressures[e][0]:g}", chart.pressures[e][1], key=f"{chart.pressures[e][0]:g} not {got[e][0]:g}"))
        if free and not any(got.values()) and len(chart.pressures) == 2 and len(side) != 1:
            file = [v for v, _ in chart.pressures.values()]
            off = all(abs(free[0] - v) >= 3 for v in file) if len(free) == 1 else all(any(abs(a - b) >= 3 for a, b in zip(free, order)) for order in (file, file[::-1]))      # two numbers and no eye: neither way round
            if off:
                out.append(_fact("Last pressure", _q(s), ", ".join(f"{EYES[e].lower()} {v:g}" for e, (v, _) in sorted(chart.pressures.items())), next(iter(chart.pressures.values()))[1], key=f"{sorted(file)} not {free}"))
    return out


def last_injection(text: str, chart: Chart, unfinished: bool = False) -> list[dict]:
    shots = [g for g in chart.given if (g["code"] == "67028" or not g["code"] and re.search(r"intra-?vitreal", g["name"], I)) and g["eye"] in ("OD", "OS", "OU")]
    out = []
    for p, rest, about, own in _parts(settled(text, unfinished), _LATER_CARE) if shots and not chart.unsigned else ():
        m = _AGO.fullmatch(p) or _SINCE.fullmatch(p) or _WITH.fullmatch(p)
        if not m or _SINCE.fullmatch(p) and rest and not re.match(r"(?:here|returns?|follow|patient|\d+[- ]year|she is here|he is here)\b", rest, I) or not m["drug"] and _of_the_body(text) or re.search(rf"\b(?:injections?|shots?|weeks?|months?|days?|years?|before|flu|{_DRUG})\b", rest, I):
            continue
        drug, long = m["drug"] or m.groupdict().get("with"), m.groupdict().get("n")
        named = cds.read(drug).ingredients if drug else frozenset()
        side, one = own and about or set(EYES), named and long        # "Vision left eye blurry. Last injection 5 weeks ago." is about whichever eye was injected then; "last Avastin 8 weeks ago", "last injection with Avastin 8 weeks ago": the last one with Avastin
        mine = [g for e in side for g in [max((g for g in shots if g["eye"] in (e, "OU") and (not one or named & cds.read(g["drug"] or "").ingredients)), key=lambda g: g["on"], default=None)] if g]
        if not mine and long and m.groupdict().get("with"):    # "last injection with Avastin 8 weeks ago", and there was never one: then the last injection is compared
            mine, one = [g for e in side for g in [max((g for g in shots if g["eye"] in (e, "OU")), key=lambda g: g["on"], default=None)] if g], None
        if not mine or named and not one and not all(cds.read(g["drug"] or "").ingredients for g in mine):
            continue
        differs = bool(named and not one and not any(named & cds.read(g["drug"]).ingredients for g in mine))
        if long and not differs:
            n = int(m["n"]) if m["n"].isdigit() else _NUMBER[m["n"].lower()]
            unit = {"day": 1, "week": 7, "month": 30, "year": 365}[m["unit"].lower()]
            differs = all(abs((chart.day - g["on"]).days - n * unit) > max(10 if unit > 1 else 3, round(n * unit * .3), unit // 2) for g in mine)
        out = []                                               # of several such sentences the last one counts
        if differs:
            file = dict.fromkeys(f"{EYES[g['eye']].lower() if g['eye'] in EYES else 'both eyes'} {g['on']:%b %-d, %Y}{' ' + g['drug'] if g['drug'] else ''}" for g in sorted(mine, key=lambda g: (g["on"], g["eye"] or ""), reverse=True))
            out = [_fact("Last injection", _q(p), ", ".join(file), key=f"{', '.join(file)} not {drug} {long and m['n']} {long and m['unit']}".lower())]
    return out


def never(text: str, chart: Chart, unfinished: bool = False) -> list[dict]:
    """"Never had an injection", and one is on file (for that eye, when an eye is named)."""
    for p, rest, about, _ in _parts(settled(text, unfinished), _LATER_CARE) if chart.given else ():
        m = _NEVER.fullmatch(p)
        if not m or _of_the_body(text) or any(not _BEFORE.match(x) for x in rest.split(", ") if x):
            continue
        kinds = list(_KNOWN.values())
        fits = kinds[0] if m["naive"] else next(kinds[int(k[1:])] for k, v in m.groupdict().items() if v and k[0] in "khj")
        of = lambda e: [g for g in chart.given if fits(g) and g["eye"] in (e, "OU")]      # noqa: E731
        had = sorted((g for e in EYES for g in of(e) if not about or e in about), key=lambda g: g["on"], reverse=True)
        if had and all(of(e) for e in about or ()):
            g = had[0]
            return [_fact("Earlier treatment", _q(p), f"{g['name']}{' ' + g['drug'] if g['drug'] else ''}{_in(g['eye'])}" + (f", and {len(had) - 1} more" if len(had) > 1 else ""), g["on"])]
    return []


def stopped_before(medications, chart: Chart, listed=()) -> list[dict]:
    """A drug that is wanted now and was taken off the list before because of a problem ("burning", "did not lower the pressure"). Not one the patient takes again since."""
    out = []
    takes = frozenset().union(*(cds.read(r["name"]).ingredients for r in listed))
    for m in medications:
        has = cds.read(m.name).ingredients
        if not has - takes or cds.only_stops(m.sig):
            continue
        for r in chart.stopped:
            why = r["stopped_reason"] or ""
            if (has - takes) & cds.read(r["name"]).ingredients and _trouble(why):
                out.append(_fact("Stopped before", "", f"{r['name']}{_in(r['eye'])}: {_q(why)}", r["on"]))
                break
    return out


# a plan that says anywhere that something is not to be done, or only another day: which drug that is about nobody can tell here
_NOT_WANTED = re.compile(r"\b(?:declin\w*|refus\w*|not|don'?t|never|instead|back-?up|alternat\w*|hold)\b", I)


def wanted(text: str) -> list[scribe.MedDraft]:
    """The drugs that are plainly prescribed: the lines one press could file (own_words.prescription knows every word around them). A drug that is asked about, explained or refused is none."""
    out = []
    said = [" ".join(text[a:b].split()) for a, b in sr.sentences(text)]
    for i, s in enumerate(said):
        after = said[i + 1] if i + 1 < len(said) else ""
        if len(s) >= 600 or after and (not _NEXT.match(after) or re.match(r"\W*allerg", after, I)) and not any(a == 0 for a, *_ in own_words._drugs(after)):
            continue                                           # "Start timolol twice a day. She declined."
        for n in dict.fromkeys(d[2] for d in own_words._drugs(s)):
            if any(n == d[2] for t in said[i + 1:] for d in own_words._drugs(t)):
                continue
            if (line := own_words.prescription(n, s, " ".join(said[:i + 1]), ask=True)) and own_words._schedule(line["sig"]):
                out.append(scribe.MedDraft(name=line["name"], eye=line["eye"], sig=line["sig"]))
    return out


def claims(text: str, chart: Chart, unfinished: bool = False) -> list[dict]:
    """What the words say about the past and the chart says otherwise. They need all the words: a sentence that was taken back says that the one before it is in doubt."""
    return [x for f in (allergies, last_pressure, last_injection, never) for x in f(text, chart, unfinished)]


_EVERY = 25                                                    # days: the labels of these drugs say every four weeks at most, and a few days either way are ordinary (ours: an eye doctor must confirm it)


_NOT_INTO_IT = re.compile(r"sub-?conj|sub-?\s?tenon|bulbar|periocular|intracam|tube|shunt|trab|lid\b", I)
_ANOTHER_REASON = re.compile(r"endophthalm\w*|\btap\b|\bantibiotics?\b|\bgas\b|\bt-?pa\b", I)


def too_soon(procedures, text: str, chart: Chart, pressed=()) -> list[dict]:
    """An injection billed for today, and the same eye had one of the same family a short while ago: a wrong eye when both are treated in turn, or one that is too early.
    It takes today's drug to say so: the one that was pressed for this eye, else the one that is named for it and not as an earlier one. pressed: the note's "Done today" answers."""
    family = cds.read("anti vegf").ingredients
    of_it = lambda words: bool(cds.read(words or "").ingredients & family)      # noqa: E731
    named = [d for q in treatments.drug_quotes(text) for d in q["drugs"] if not d["past"]]
    out = []
    for e in sorted({x["eye"] for x in treatments.done(procedures) if x["code"] == "67028" and x["eye"] in EYES}):
        mine = [d.drug for d in pressed if d.code == "67028" and d.eye == e and d.drug]
        if not (all(map(of_it, mine)) if mine else not _ANOTHER_REASON.search(text) and any(of_it(d["drug"]) and (not d["eyes"] or e in d["eyes"]) for d in named)):
            continue
        had = sorted((g for g in chart.given if g["eye"] in (e, "OU", "NA") and not _NOT_INTO_IT.search(g["name"])
                      and (g["code"] == "67028" or not g["code"] and (of_it(g["name"]) or re.search(r"inject", g["name"], I)))), key=lambda g: g["on"], reverse=True)
        for g in had:
            what = g["drug"] or g["name"]
            if g["eye"] == "NA" or not (r := cds.read(what)).ingredients:
                break                                          # a later one, and nobody knows what it was or in which eye: "the last one" cannot be said
            if r.ingredients & family:
                if 0 < (n := (chart.day - g["on"]).days) < _EVERY:
                    out.append(_fact(f"{EYES[e]}, injection", "one more", f"{what}, {n} day{'s' if n > 1 else ''} before this visit", g["on"]))
                break
    return out


# ---------- the route ----------

LONG = 40_000                                                  # letters; an hour of speech. More is not compared: it would take seconds each time


class Heard(BaseModel):
    """transcript: the dictated text as it stands. The rest: the note, once there is one, as it stands on the screen."""
    model_config = ConfigDict(extra="forbid")
    transcript: str = Field("", max_length=100_000)
    told: list[Sentence] = Field([], max_length=MOST)
    findings: scribe.Exam | None = None
    billing: scribe.Billing | None = None
    orders: list[scribe.Order] = []
    medications: list[scribe.MedDraft] = []
    follow_up: str | None = Field(None, max_length=4000)
    treatments: list[Detail] = Field([], max_length=40)          # the drugs pressed under "Done today"


def newest_pressures(past: each_eye.Past) -> dict:
    """eye -> (value, day) of the last signed visit alone: an older value must not be shown as the last one. Nothing when that visit's eyes were corrected afterwards."""
    v = past.visits[0] if past.visits else None
    if not v or any(each_eye.SPEAKS_OF_AN_EYE.search(a) or re.search(r"pressure|iop|tension", a, I) for a in v["amended"]):
        return {}
    return {e: (float(v["findings"][k]), v["on"]) for e, k in (("OD", "iop_od"), ("OS", "iop_os")) if v["findings"].get(k) is not None}


def _chart(conn, e, lists, past: each_eye.Past) -> Chart:
    pid = e["patient_id"]
    # a visit in between that nobody has signed yet: the last pressure and the last injection may be there, so nobody can say what they were
    between = conn.execute("SELECT 1 FROM encounters WHERE patient_id = %s AND encounter_id <> %s AND status IN ('queued', 'in-progress') AND date_of_service <= %s AND date_of_service >= %s LIMIT 1",
                           (pid, e["encounter_id"], e["date_of_service"], past.visits[0]["on"] if past.visits else dt.date.min)).fetchone()
    with audit.again(conn):
        gone = audit.read(conn, "medications", conn.execute("SELECT med_id, name, eye, stopped_reason, stopped_at::date AS on FROM medications WHERE patient_id = %s AND status = 'stopped' AND NOT mistake AND stopped_reason <> '' "
                                                             "AND stopped_encounter IS DISTINCT FROM %s ORDER BY stopped_at DESC LIMIT 200", (pid, e["encounter_id"])).fetchall(), "med_id")
    return Chart(e["date_of_service"], lists["allergies"], {} if between else newest_pressures(past), [g for g in past.given if g["on"] < past.day], gone, bool(between))


def named(assessment: str | None, text: str, codes=None) -> list[scribe.Diagnosis]:
    """The diagnoses the physician's words really give: what the assessment names (or `codes`, the note's own), without those whose words are denied, only possible, a relative's, over, never said, or of another eye."""
    if codes is None:
        found, n = diagnosis_search.for_assessment(assessment) if assessment else ([], 0)
        codes = found[:n]
    return [d for d in codes if not diagnoses.issues([d], text)]


def _good_eye(assessment: str | None) -> bool:
    """"Wet AMD, right eye not involved.": the eye that is named behind the comma need not be the one with the disease."""
    for a, b in sr.sentences(assessment or ""):
        parts = (assessment or "")[a:b].split(",")
        if any(sr.sides(p) and not _ONLY_EYE.fullmatch(p) and not sr.sides(",".join(parts[:k])) for k, p in enumerate(parts) if k):
            return True
    return False


# What the comparison rests on: "cup 0.4" was seen, 0.2 is another warning; "0.4, notch at 7 o'clock" is not.
_VALUE = {"cup": each_eye.cup, "cataract": each_eye.grade, "vision": lambda w: re.findall(r"\d+", w)}


def _of_an_eye(facts: list[dict]) -> list[dict]:
    return [_fact(f"{x['eye']}, {x['what']}", x["now"], x["then"], x["on"], key=f"{x['then']} not {_VALUE[x['what']](x['now']) if x['what'] in _VALUE else ''}") for x in facts]


def _why(alert: dict) -> list[str]:
    """What a warning about a drug rests on: "asthma" put away says nothing about the heart block that is named a minute later."""
    b = alert.get("bound") or {}
    r = b.get("record") or {}
    return [str(x).lower() for x in (r.get("description") or r.get("code") or r.get("substance"), b.get("why")) if x]


@app.post("/encounters/{encounter_id}/listen")
def listen(encounter_id: UUID, body: Heard, user=Depends(auth.require_role("provider")), conn=conn_for):
    """What was said, against this patient's chart. Reads only; a fault in here is logged and answers "nothing", never an error in the middle of a dictation."""
    e = _own_open_encounter(conn, encounter_id, user, lock=False)
    with audit.again(conn):
        lists = chart_lists(conn, e["patient_id"], active_only=True)
        tech = scribe_input(conn, e)
        text = deid.mask(body.transcript, e["first_name"], e["last_name"], e["dob"])
        if body.findings:
            text = _latest_draft(conn, e)["transcript"]
        said = said_risks.names(lists, said_today(conn, e, body.transcript, body.told))
    # two people shared this chart once: of whom the old exams and treatments are, nobody has sorted out yet. The drug check and the allergies count all the same
    shared = join_charts.mixed_up(conn, e["patient_id"], "provider")
    past = None if shared else each_eye.history(conn, e)
    chart = _chart(conn, e, lists, past) if past else Chart(e["date_of_service"], lists["allergies"])
    try:
        facts = _facts(e, body, text, lists, tech, chart, past)
    except Exception as exc:
        log.error("listen: %s", logsafe.error(exc))
        facts = []
    if body.findings:       # what is still open while the patient is here; a fault in one of the two never costs the other
        try:
            with audit.apart(conn), audit.again(conn):
                facts += before_leaving.lines(conn, e, body, shared)
        except Exception as exc:
            log.error("before leaving: %s", logsafe.error(exc))
    return {"facts": facts, "said": said}


def _facts(e, body: Heard, text: str, lists: dict, tech: dict, chart: Chart, past) -> list[dict]:
    """Before there is a note: the dictation. Once there is one: the note as it stands on the screen, because that is what gets signed, and correcting it there takes the line away."""
    if body.findings:
        note, orders, meds, drugs = body.findings, body.orders, body.medications, []
        billing = body.billing and body.billing.model_copy(update={"icd10_codes": named(None, text, body.billing.icd10_codes)})
        said = ". ".join(x.strip(" .") for x in (note.assessment_text, note.plan_text) if x)
        if not _NOT_WANTED.search(note.plan_text or ""):
            meds = [*meds, *wanted(". ".join(s for s in settled(note.plan_text or "") if s))]       # "start timolol" in the plan and no prescription yet: asked about at this very moment, so what is known about it belongs beside it
    else:
        said, text = text, ". ".join(s for s in settled(text, True) if s and not _IT_IS.fullmatch(s))
        heard = scribe.offline(text)
        note, orders, meds = heard.findings, heard.orders, wanted(text)
        # what is billed or done nobody has checked yet: "never had injections" would be an injection
        billing = heard.billing.model_copy(update={"icd10_codes": named(note.assessment_text, text), "procedures": []})
        # the note does not exist yet, so nobody has looked at its drugs; afterwards the review says it
        drugs = [_fact("Drug check", "", a["message"], key="|".join([a["id"].split(":")[1], a["id"].rsplit(":", 1)[-1], *sorted(cds.read(((a.get("bound") or {}).get("med") or {}).get("name") or a["message"]).ingredients), *_why(a), *said_risks.names_of(text, a["id"].rsplit(":", 1)[-1])]))
                 for a in drug_check.visit(lists, text, meds, [], None, billing.icd10_codes, _plan_words(note), e["dob"], e["date_of_service"]) if a["severity"] == "stop"]
    of_eyes = billing if body.findings or not _good_eye(note.assessment_text) else billing.model_copy(update={"icd10_codes": []})
    eyes = each_eye.today({**tech, **note.model_dump()}, of_eyes, orders, past) if billing and len(text) < LONG else []
    if not body.findings and any(x["now"] == "nothing said" for x in eyes):      # the other half of it may come in the next sentence
        eyes = [x for x in eyes if x["what"] not in {y["what"] for y in eyes if y["now"] == "nothing said"}]
    if _MOVED.search(f"{text} {said}"):
        eyes = [x for x in eyes if x["what"] in ("lens", "cup", "cataract", "artificial eye", "laser capsulotomy")]
    return list({x["id"]: x for x in (too_soon(body.billing.procedures, text, chart, body.treatments) if body.findings and body.billing else []) + _of_an_eye(eyes) + drugs + (claims(said, chart, unfinished=not body.findings) if len(said) < LONG else []) + stopped_before(meds, chart, lists["medications"])}.values())[:6]
