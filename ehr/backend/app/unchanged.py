""""Exam unchanged": the findings of the last signed exam, offered with their date, and filed only by a press.

The commonest visit there is: the patient comes back, nothing has changed, and the physician says so in three words. Before, those words were a question with
nothing to press but "Leave it out", or no question at all ("Same as last visit."), and the exam stayed empty.

The rules, and why they are strict: a finding copied by mistake is a finding nobody saw.
- Nothing is offered unless the words were said, and nothing is filed unless it is pressed.
- A sentence counts only when EVERY word of it is known here (`claims`): "Itching the same as last visit" is no exam. To allow a wording add its words.
- Only the structures and the eye the words cover, each into an EMPTY field. What was said today of a structure keeps it out (`_today`).
- Not offered, but named with the reason: what an operation or a laser since then changed, what spoke of that day ("new hemorrhage", "improved"), and
  everything of a visit that was corrected after signing.
- Whatever today's words say that may speak against "unchanged" stands beside the lines; a correction right behind the words takes the lines away.
- A finding taken over keeps the date on which it was really described (`taken`): computed from the signed notes, never typed.
"""
import functools
import logging
import re
from dataclasses import dataclass, field
from functools import lru_cache

from . import coverage as cov
from . import logsafe
from . import normal_exam as ne
from . import said_findings as sf
from . import scribe_review as sr

log = logging.getLogger("aetheris.unchanged")

I = re.I
FIELD = "findings[unchanged]"
DOUBT = "findings[taken over]"
FIELDS = tuple(f"{f}_{e}" for f in ne.WHOLE for e in ("od", "os"))

_N = r"(?:an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\d+|a few|several)"
_MONTH = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|october|nov(?:ember)?|dec(?:ember)?)\.?(?: \d{1,2}(?:st|nd|rd|th)?)?"
_LAST = r"(?:(?:the|her|his|their|my|our) )?(?:very )?(?:last|previous|prior|most recent|earlier) (?:(?:clinic|office|signed|eye|dilated) )?(?:visits?|time|exam(?:ination)?s?|appointment|check(?:up)?|notes?|findings|year|month|week|one)"
_I_LAST = r"(?:when |what )?(?:i|we) (?:last |previously )?(?:saw|documented|noted|described|recorded|found|wrote|dictated|examined)(?: (?:her|him|them|it|this patient|the patient))?(?: last)?"
_WHEN = rf"(?:(?:the |her |his )?(?:visit|exam) (?:of|on|from) \[date\]|{_LAST}|(?:about |around )?{_N} (?:day|week|month|year)s? ago|{_I_LAST}|(?:last |this |early |late )?{_MONTH}(?: (?:of )?\d{{4}})?|(?:19|20)\d\d|\[date\]|(?:over|for|in) (?:the )?(?:last |past )?(?:{_N} )?(?:day|week|month|year)s?|the (?:one|exam) (?:in|from|of) {_MONTH}|baseline|before|prior|previous|last (?:spring|summer|fall|autumn|winter))"
_REF = rf"(?:(?:as|from|since|to|with|like|than|at|on|in|of|when|compared|comparison|relative|versus|vs) )*{_WHEN}"
_SEEN = r"(?:(?:already|was|were|is|it|they|i|we|had|have|been|documented|noted|described|recorded|dictated|written|seen|found|saw) )*"
_VERY = r"(?:(?:quite|nearly|exactly|pretty|much|very|essentially|basically|about|all|just|still|completely|entirely|clinically|grossly|largely|otherwise|looks?|the) )*"
_NEW = r"(?:(?:any|significant|interval|other|new|real|appreciable|major|further|notable|clinically|clinical|at all) )*"
# the ways to say "unchanged"; "stable" counts only when a part of the exam is named: "Stable." alone is about the patient
SAME = re.compile(rf"\b(?:(?:do(?:es)? not|don't|did not|didn't|cannot|can't) (?:really )?(?:see|notice|find|appreciate) (?:a |an |any ){_NEW}(?:changes?|difference)|unchanged|identical|(?:has|have|had) ?(?:not|n't) changed|(?:hasn't|haven't) changed|did ?(?:not|n't) change|(?:no|without|zero) {_NEW}(?:changes?|difference)|not(?:hing| anything)? (?:else )?(?:is |has |looks )?(?:new|different|changed)"
                  rf"|no new (?:findings|changes)|{_VERY}(?:the )?same|(?:just |exactly |much )?(?:as|like) {_SEEN}{_REF}|as before|(?:has|have) not (?:progressed|changed)|no (?:interval )?progression(?: of)?|(?:as |per |as per )(?:previously )?(?:documented|noted|described|recorded)(?: (?:previously|before|{_REF}))|(?:as )?per {_LAST}|as previously (?:documented|noted|described|recorded)|(?:similar|comparable) to {_REF}|consistent with {_LAST}|(?:nothing|everything)'?s? (?:has )?(?:not )?changed(?<!everything changed)|at (?:her |his |the )?baseline|ditto(?: {_LAST})?|nc)\b", I)
I_SAW = re.compile(rf"\b(?:as|to|from) (?:what|when|how) (?:i|we) (?:last )?(?:saw|documented|noted|described|recorded|found|wrote|dictated|examined)(?: (?:her|him|them|it|this patient|the patient))?\b(?: (?:in|on|at)\b)?", I)      # "the same as what I documented in August"
STABLE = re.compile(r"\b(?:stable|unchanging|(?:holding )?steady|static)\b", I)
COPY = re.compile(r"\b(?:copy|carry (?:forward|over)|bring (?:forward|over)|pull (?:forward|over|in)|repeat|use|import) (?:over )?(?:the |her |his |my )?(?:exam(?:ination)?|findings)? ?(?:of |from )?(?:the |her |his |my )?(?:last|previous|prior) (?:exam(?:ination)?|visit|findings|time|note)(?:'s (?:exam|findings))?(?: forward| over)?\b|\b(?:copy|carry|bring|pull) (?:forward|over) (?:the |her |his |my )?exam(?:ination)?\b|\b(?:copy|carry|bring|pull) (?:the |her |his |my )?exam(?:ination)? (?:forward|over)\b", I)
THE_OTHER = re.compile(r"^(?!.*\bexam)(?=.*\b(?:same|identical|like|difference)\b)(?=.*\b(?:left|right|both|od|os|ou|eyes?|bilaterally|sides?)\b)|\b(?:same|identical|like|different|difference)\b.*\b(?:the |her |his )?(?:left|right|other|fellow|between|od|os)\b|\b(?:left|right|od|os)\b.*\b(?:same|identical|like)\b", I)
LAST_VISIT = re.compile(rf"(?:\b|(?<= )){_WHEN}(?:\b|(?<=\]))", I)
SOUND = re.compile(r"\bno new findings\b", I)                                    # "Exam same as three months ago, no new findings."
FILL = set("""the a an and are is was were be been has have on in of for at to both each eye eyes side sides ou bilaterally looks look looking appears appear remains remain still again today now visit here
his her their patient patient's patients either everything all findings finding exam examination exams examined overall well also then yes okay ok so very really basically essentially i we see it this that these
those there right left quiet eye's as with by from since again's your me nothing's continues continue stays staying show shows great good been pe nothing changes had bit""".split())
# the structures by name; a finding ("drusen unchanged") says less than its field may hold and stays the question it was
NAMED = [(re.compile(rf"\b(?:{p})\b", I), f) for p, f in (
    (r"(?:optic )?(?:nerve(?: head)?s?|dis[ck]s?)|cup(?:s|ping)?(?:[ -]to[ -]dis[ck](?: ratios?)?)?|cds?(?: ratios?)?|c\/d(?: ratios?)?", ("optic_nerve",)), (r"(?:upper |lower )?(?:eye)?lids?(?: and lashes)?|adnexa", ("lids",)), (r"conjunctivas?|conjunctivae", ("conjunctiva",)), (r"corneas?|corneae", ("cornea",)),
    (r"anterior chambers?|chambers?|a/c", ("anterior_chamber",)), (r"iris(?:es)?|irides", ("iris",)), (r"(?:crystalline )?lens(?:es)?|cataracts?", ("lens",)), (r"vitreous", ("vitreous",)), (r"maculas?|maculae", ("macula",)),
    (r"(?:retinal )?(?:blood )?vessels|vasculature", ("vessels",)), (r"(?:retinal |peripheral )?periphery|peripheral retinas?", ("periphery",)), (r"retinas?", ("macula", "vessels", "periphery")))]
EXCEPT = re.compile(r"\b(?:with the exceptions? of|except(?:ing)?(?: for| that)?|apart from|aside from|other than|save for|but for|but with|but|however|though|although|only)\b", I)
# what a day's words say of that day: they cannot be said again later
OF_THAT_DAY = re.compile(r"\b(?:residual|persist\w+|remaining|new|newly|worse\w*|better|improv\w+|resolv\w+|clearing|healing|increas\w+|decreas\w+|progress\w+|regress\w+|larger|smaller|bigger|more|less|enlarg\w+|recurren\w+|today|yesterday|now|recent\w*|since|than|again|"
                         r"unchanged|same|stable|no change|interval|compared|was|were|gone|quieter|subsid\w*|starting|started|begun|planned|scheduled|removed|see (?:drawing|photos?|oct|above|below|note)|as (?:above|below|in|on)|first seen|(?:well|partially|partly|poorly) seen|dilation|no longer|will|next|per|in (?:19|20)\d\d|laser (?:done|placed|today)|settling|at the moment|waxing|horseshoe|down to|not all|like the|drawing|oct|surgery|gas|oil|\d+ ?%|days?|weeks?|hours?|"
                         r"(?:not|no longer|poorly|barely|partly|partially) (?:well )?(?:visible|visuali[sz]ed|examined|viewed|appreciated)|refus\w+|declin\w+|could ?(?:not|n't)|cannot|can't|(?:poor|hazy|partial|no|obscured) view|obscur\w+|undilated|seen to|equator only|down from|up from|from \d+|"
                         r"hyphema|hypopyon|ulcer\w*|infiltrat\w+|abrasion|epithelial defect|foreign body|dendrit\w+|lacerat\w+|(?<!no )(?<!without )detach(?:ed|ment)|(?:dis[ck]|drance|vitreous|flame|subretinal|subconj\w*) (?:h(?:a)?em\w+)|(?:3|4|three|four) ?(?:\+|plus) (?:cells?|flare)|"
                         r"previous\w*|prior|last|post-?op\w*|pod\W?\d*|day \d+|week \d+|status post|s/p|following|after|dilated|not (?:seen|examined|done|checked|dilated|assessed|visuali[sz]ed)|unable|deferred|no view|"
                         r"limited|fresh|acute|just|injection site|bubble|sutures?|flap|(?:\d{1,2}/){1,2}\d{2,4})\b", I)
CHANGE = re.compile(r"\b(?:worse\w*|new|newly|progress(?:ed|ing|ion|es)|increas\w+|enlarg\w+|chang(?:ed|es|ing)|developed|bleeding|recurred|recurrence|not (?:the same|unchanged|stable)|un ?stable|grew|grown|spread(?:ing)?|advanc(?:ed|ing))\b", I)
CHANGE_THERE = re.compile(rf"{CHANGE.pattern}|\b(?:larger|bigger|smaller|more|less|denser|better|decreas\w+|improv\w+|resolved|healed|gone|cleared|different|now|today|leaking|no longer)\b", I)      # counts beside a structure
NO_CHANGE = re.compile(r"\b(?:no|not|without|den(?:ies|ied)|nothing|never)\b(?: any)?(?: \w+){0,2}? (?:new|worse\w*|chang(?:es?|ed)|progress(?:ion|ed)|increased?|recurrence)\b(?! (?:the same|stable))[^.,;]*", I)
# not a change since the last visit: one eye beside the other, when it bothers, what was done today after the exam
BESIDE = re.compile(r"\b(?:more|worse|greater|denser|larger|less|better) (?:in the \w+ )?than (?:in |on )?(?:the |her |his )?(?:left|right|fellow|other|od|os)\b|\b(?:worse|better|more|less) (?:in the|at|with|when|while|on|after|by|during)\b(?! (?:the |her |his )?(?:left|right|od|os))", I)
RECENT = re.compile(rf"\b(?:{_N} (?:day|week|month)s? (?:ago|out)|last (?:week|month)|recent(?:ly)?|post-?op\w*|since (?:the |her |his )?(?:last|surgery)|day \w+ after)\b", I)
STILL = re.compile(r"[\s,;.]*\b(?:unchanged|stable|no changes?|same as (?:before|last (?:visit|time)))\W*$", I)      # "0.5, unchanged": 0.5 was described
NOT_THE_EYE = re.compile(r"\b(?:glasses|spectacles?|prescription|patient|job|insurance|address|pharmacy|phone|contact lens(?:es)?|contacts|floaters? precautions)\b", I)
NOT_AN_EXAM = re.compile(rf"{ne.MEDICINE.pattern}|\b(?:history|histories|allerg\w+|medical|health|insurance|address|pharmacy|smok\w+|symptoms?|complain\w*|vision|acuity|pressures?|iop|glasses|refraction|prescription|refills?|taking|using|tak(?:es|en)|uses|hx|pmh|ros|"
                         r"diabetes|sugars?|a1c|blood)\b", I)
# What is SURELY about something else. Whatever is said beside or after "unchanged" and is not one of these stands beside the lines: two reviewers walked past a
# list of bad words 254 times ("Just the right eye.", "Left is 0.6.", "The right eye is pink."). To make the card quieter add WORDS here, never relax `_quiet`.
_TOPIC = set("""vision visions acuity va sees seeing refraction glasses contacts pressure pressures iop iops tension tensions pupils pupil motility eoms eom confrontation sugar sugars a1c drops drop meds medication medications medicine medicines
    pain complaints complaint symptoms symptom questions photophobia floaters flashes return returns follow followup recheck appointment visit happy comfortable compliant compliance adherent refill refills glaucoma cataract cataracts poag ntg oht amd retinopathy
    diabetes presbyopia myopia hyperopia astigmatism oct""".split())
_KNOWN = _TOPIC | set("""the a an and or are is was in on of at both each eye eyes right left od os ou with without no none new denies she he they her his their patient has have had today now also very well good fine great doing feels feeling well-controlled controlled
    stable unchanged same as before last time time's goal target within range normal full equal round reactive using uses taking takes tolerating tolerates every day daily night nightly bedtime once twice three four times week weeks month months year years
    for to be it this all her any other mild moderate severe early advanced primary open angle angles type two 2 age related ocular hypertension suspect suspects nuclear sclerosis cortical intermediate syndrome mellitus
    refractive error correction corrected uncorrected cc sc pinhole improves applanation tonopen goldmann mmhg by about not visually significant remain remains continue continues current currently
    bilateral bilaterally overall still okay ok yes so then i we discussed reviewed answered six two five eight ten twelve sixteen""".split())
_DISEASES = set("macular degeneration drusen dry nonexudative blepharitis background nonproliferative diabetic edema eyelids meibomian gland dysfunction".split())      # in the assessment only: "Eyes are dry." is a finding
_DOSE = re.compile(r"\b(?:20/\d+(?: ?[-+] ?\d)?|[1-9]\d?|a1c (?:is |of |was )?\d+(?:\.\d)?)(?![\d.]|\s?(?:\+|plus))", I)
_FINDING_NOW = re.compile(r"(?<![\d.])0?\.\d+(?!\d|\s?(?:%|percent))|\b(?:[1-4]|one|two|three|four)\s?(?:\+|plus)|\btrace\b|\brare\b", I)      # "0.8 on the right though", "three plus both eyes"
_CUP = re.compile(r"(?<![\d.])0?\.[1-9]\d?(?!\d|\s?(?:%|percent))", I)
_PLAN_LINE = re.compile(r"^\W*(?:(?:assessment|impression|plan|the plan(?: is)?|and|then|so|also|okay|we|i|she|he|will|we'll|i'll|she'll|he'll|to|should|can|please|today|first|second|\d) ?[:,.]? )*(?:plan|continue|keep|stay|start|stop|hold|use|add|switch|taper|refill|resume|return|follow|"
                        r"come|rtc|re-?check|repeat|see|call|refer\w*|schedule|order|obtain|get|oct|visual fields?|fields?|photos?|imaging|discuss\w*|counsel\w*|educat\w*|review\w*|recommend\w*|observ\w*|monitor\w*|watch|warm|artificial|preservative|lid hygiene|eyelid hygiene|areds|letter|send|same|no (?:new )?(?:drops?|"
                        r"treatment|surgery|laser|injection)|no changes? (?:to|in)|new glasses|glasses|update|inject\w*|bring|write|prescribe|good control|precautions|importance|plan is|cataract surgery|laser|next|risks?|patient|wear|sunglasses|ultraviolet)\b", I)
_ABOUT = set("just only at least that is for meaning i mean anyway one though part portion this said".split())
OF_THE_EXAM = re.compile(r"\b(?:scratch|leave out|ignore|delete|forget|strike|disregard|remove|skip|cancel|redo|correct|change|wrong|not|never mind)\b[^.]*\bexam", I)
HE_SAYS = re.compile(r"\b(?:she|he|they|patient|pt|mom|dad|mother|father|wife|husband|daughter|son|tech\w*) (?:just |also )?(?:says?|said|tells?|told|feels?|felt|reports?|reported|thinks?|states?|stated|notes?|believes?|denies)\b", I)
RETINA_SAW = re.compile(r"\b(?:saw|seen by|sees|seeing|went to|visit(?:ed)?(?: with)?|per|with) (?:the |her |his )?(?:retinal?|glaucoma|corneal?|oculoplastics?|neuro\w*)(?: (?:specialist|doctor|clinic|service|doc|people|team))\b|\b(?:saw|seen by|per) (?:the |her |his )?(?:retina|cornea|glaucoma)\b|\b(?:retina|cornea|glaucoma)(?: (?:specialist|doctor|clinic|service))? (?:saw|sees|says|said|thinks|examined|did|injected)\b", I)
NOT_TODAY = re.compile(rf"\b(?:was|were)\b(?!.*\b(?:as|from|since|than|to|with|compared)\b).*\b(?:at|in|on)? ?{_WHEN}|^\W*(?:(?:at|in|on) )?(?:{_WHEN})\W+(?:the |her |his |my |on )?(?:\w+ )?(?:exam\w*|everything|it|slit lamp|fundus|dis[ck]s?|nerves?|macula\w*|dilated)\b(?!.*\b(?:from|since|than|to|compared) )|\b(?:stable|unchanged) (?:at|in|on) {_WHEN}", I)      # "The exam was stable at the last visit."
PARTLY = re.compile(r"\bdilat\w*|\b(?:is|was|will be) driving\b(?! at night)|\b(?:has|had|needs?|wants?) to drive\b|\bdriv(?:es?|ing|ove) (?:herself|himself|home|today|back|here)\b|\bno drops (?:today|in)\b|\bonly (?:\w+ )?(?:looked|did|checked|examined|saw)\b|\bskip\w*|\b(?:tele|video|phone)\w*\b|\bnot done\b|\bdefer\w*|\bpatched\b|\bhold still\b|\bcooperat\w+|\bsegment only\b", I)
DONE_DILATED = re.compile(r"\b(?:was |were |is |are )?dilated (?:today|with|at|both eyes|ou|exam|fundus|eye)\b|^\W*(?:she |he |patient |eyes )?(?:was |were |is |are )?dilated\W*$|\bon dilat\w+", I)
# taken back or somebody else's: the words were no exam of today by this physician
WITHDRAWN = re.compile(rf"{sr.CORRECTION.pattern}|{ne.TAKEN_BACK.pattern}|{sf.SAID_WRONG.pattern}|{sf.REVERSED.pattern}|^\W*(?:(?:no|well|not)\s*[,.]|(?:hmm|hold on|hang on|except|but|although|however|not (?:the|in|on|exactly|quite|really))\b)", I)
THEIRS = re.compile(r"\b(?:seen|examined|evaluated|went|visited|checked|looked at)\b.*\b(?:er|emergency|urgent care|outside|elsewhere|hospital|walk-in|school|work)\b|\b(?:outside|old|previous) (?:records?|notes?|report)\b|\b(?:records?|report|letter) (?:from|shows?|says?|states?)\b|\b(?:dr|doctor|resident|fellow|optometrist|technician|tech|colleague|outside|referring|notes? (?:says?|said|reads?)|reported|told|according)\b", I)
# an operation since then, and the structures it changes. Injections change none of them by name: what the physician calls unchanged is what they see.
_OPS = [(re.compile(p, I), f) for p, f in (
    (r"\b(?:66821|yag(?! (?:pi|irid\w+|laser irid\w+))|capsulotomy)\b", ("lens", "vitreous")), (r"\b(?:6[56]\d\d\d|cataract (?:surgery|extraction|removal|operation)|phaco\w*|ce ?[/,&]? ?(?:with |and )?(?:pc ?)?iol|cataracts? (?:(?:was|were|is|are|been|got) )?(?:removed|taken out|out|done|operated|fixed)|(?:removed|took out|had) (?:\w+ ){0,2}cataracts? (?:removed|out|taken out|done|fixed)|iol (?:exchange|implant\w*)|lens (?:exchange|implant\w*))\b", ne.FRONT[1:] + ("vitreous",)),
    (r"\b(?:lpi|iridotomy|iridectomy|trabeculectomy|tube shunt|migs|goniotomy|istent|canaloplasty)\b", ("conjunctiva", "anterior_chamber", "iris", "lens")), (r"\b(?:vitrectomy|ppv|retinal detachment repair|buckle|membrane peel\w*|pneumatic\w*)\b", ("lens", *ne.BACK, "anterior_chamber", "conjunctiva")),
    (r"\b(?:focal laser|grid laser|macular laser)\b", ("macula",)), (r"\b(?:prp|panretinal|retinopexy|barrier laser|laser retinopexy)\b", ("periphery",)), (r"\b(?:keratoplasty|corneal transplant|dsaek|dmek|pkp?|lasik|crosslinking|foreign body)\b", ("cornea", "anterior_chamber", "conjunctiva")),
    (r"\bpterygium (?:excision|removal|surgery)\b", ("conjunctiva", "cornea")), (r"\b(?:blepharoplasty|ptosis repair|chalazion|entropion|ectropion|lid (?:surgery|repair))\b", ("lids",)))]
OPERATION = {"65855": (), "66761": ("iris", "anterior_chamber"), "66821": ("lens", "vitreous"), "67210": ("macula",), "67228": ("periphery",), "68761": ("lids", "conjunctiva", "cornea"), "67820": ("lids", "conjunctiva", "cornea"), "67028": (), "68200": (), "67500": (), "67515": (), "67516": (), "67027": ("vitreous",)}
WORDS = {"anterior_chamber": "anterior chamber", "optic_nerve": "optic nerve"}
IN = {"OD": "right eye", "OS": "left eye", "OU": "both eyes"}


@dataclass(frozen=True)
class Claim:
    quote: str
    families: tuple
    eyes: frozenset
    at: int                          # the sentence it stands in
    named: bool                      # a structure was named: only its own fields answer it
    scoped: bool                     # the exam or a part of it was named, or a structure
    sure: bool                       # the exam, a part of it or the last visit was named: it asks even when some of the exam was dictated
    but: str = ""                    # what stands beside it as an exception, in its own words

    @property
    def cells(self) -> set:
        return {f"{f}_{e.lower()}" for f in self.families for e in self.eyes}


@dataclass
class Last:
    """The last signed exam: what may be offered of it, each with the day it was described."""
    visit: str
    on: str                                              # the day of that visit
    provider: str = ""
    fields: dict = field(default_factory=dict)           # name -> {"words", "since"}
    out: dict = field(default_factory=dict)              # name -> why it is not offered
    was: dict = field(default_factory=dict)              # name -> its words that day, for those
    amended: list = field(default_factory=list)          # corrections written after signing, as (day of the visit, words): nothing is offered beside them
    note: str = ""                                       # everything that note says, lower case: an operation it knows of changed nothing since
    assessment: str = ""                                 # its assessment: the same disease said again is no news


def _scope(words: str) -> tuple[tuple, str, bool, bool]:
    """(structures, what is left of the words, was a part of the exam named?, was a structure named?)"""
    low, fams, part, one = words.lower(), [], False, False
    for rx, f in ne.SCOPES:
        if rx.search(low):
            low, part = rx.sub(" ", low), True
            fams += [x for x in f if x not in fams]
    for rx, f in NAMED:
        if rx.search(low):
            low, one = rx.sub(" ", low), True
            fams += [x for x in f if x not in fams]
    if ne.EXAM.search(low) or ne.ELSE.search(low):
        low, part = ne.ELSE.sub(" ", ne.EXAM.sub(" ", low)), True
        if ne.ELSE.search(words.lower()) and one:        # "Rest of the lens"
            low += " unknown"
    return tuple(f for f in ne.WHOLE if f in fams), low, part, one


def _claim(words: str) -> tuple | None:
    """One statement whose every word is known, or None: (structures, eyes, part, structure named, last visit named)."""
    low = " ".join(words.replace("’", "'").split())
    hit = SAME.search(low) or COPY.search(low)
    if hit and THE_OTHER.search(low) and not LAST_VISIT.search(low):          # "Left eye: same." is the right eye's exam of today, not the last one's
        return None
    fams, left, part, one = _scope(re.sub(rf"\b{_REF}(?!\w)", " ", COPY.sub(" ", SAME.sub(" ", low))))
    if not hit:
        part = part or bool(re.search(r"\beverything\b|\ball (?:the )?findings\b", low))
        if not STABLE.search(low) or not (part or one):
            return None
        left = STABLE.sub(" ", left)
    left = re.sub(rf"\b{_REF}\b", " ", sr.SIDE.sub(" ", SOUND.sub(" ", I_SAW.sub(" ", left))))
    if set(re.findall(r"[a-z0-9'+/.]+", left.replace("'s ", " "))) - FILL - {".", "'"}:
        return None
    return fams or ne.WHOLE, frozenset(sr.sides(low) or {"OD", "OS"}), part, one, bool(LAST_VISIT.search(low) or COPY.search(low) or I_SAW.search(low))


_CUTS = re.compile(r"[,;:]|\s[-–—]+\s|\.(?=\s*$)|(?P<and>\s+and\s+(?=(?:the |her |his )?(?:(?:entire |whole |eye )?exam|slit lamp|dilated|fundus|anterior seg|posterior seg)))|(?P<so>\s+(?:so|and)\s+(?=(?:we|she|he|i|will|continue|return)\b))|(?P<num>\s(?=(?:pressures?|iop|visions?|va|acuity)\b))", I)
WELL = re.compile(r"\b(?:doing|feeling|feels|happy|well|comfortable|no complaints|here for)\b", I)


@lru_cache(256)
def claims(text: str) -> tuple:
    """Every "unchanged" said about today's exam. text: the physician's words (coverage.physician_words)."""
    if not (SAME.search(text) or STABLE.search(text) or COPY.search(text)):
        return ()
    out, spans, judged, said = [], sr.sentences(text), False, ""
    for n, (s, e) in enumerate(spans):
        sent = text[s:e]
        judged = judged or bool(ne.SECTION.match(sent) or ne.SPOKEN_SECTION.search(sent))
        if len(sent) < 600 and (SAME.search(sent) or STABLE.search(sent) or COPY.search(sent)) and not cov.QUESTION.search(sent):
            at, before, held, lead, start = 0, "", "", "", 0
            cut = []
            for m in _CUTS.finditer(sent):
                left = sent[cut[-1].end() if cut else 0:m.start()]
                if m["and"] and (_scope(left)[2] or _scope(left)[3] or not NOT_AN_EXAM.search(left) and not WELL.search(left)) or m["so"] and not _claim(left) or m["num"] and (not _claim(left) or re.search(r"\b(?:in|of|to|with|and|or|for)$", left)):
                    continue
                cut.append(m)
            for a, b in zip([0, *(m.end() for m in cut)], [*(m.start() for m in cut), len(sent)]):
                part, but = sent[a:b], ""
                if held and not part.strip():
                    continue
                m = EXCEPT.search(part)
                if m and part[:m.start()].strip(" ."):
                    part, but = part[:m.start()], sent[a + m.start():].strip(" .")
                elif m and not (out and out[-1].at == n) and not before.strip() and not lead:      # "Other than the left lens, exam unchanged"
                    lead, at = part.strip(" ."), b + 1
                    continue
                elif m:                                                      # "Exam unchanged, except ..."
                    if out and out[-1].at == n and not out[-1].but:
                        out[-1] = _with(out[-1], but=_real(sent[a:]))
                    break
                whole = f"{held} {part}".strip()
                c = _claim(whole)
                if c and not (judged and not c[2]):
                    fams, eyes, scoped, one, ref = c
                    if out and out[-1].at == n and not (scoped or one or sr.sides(part)):      # "Exam same as three months ago, no new findings"
                        out[-1] = _with(out[-1], quote=" ".join(sent[start:a + len(part)].split()).strip(" ,;:"), but=out[-1].but or _real(but))
                    elif scoped or one or not (before.strip() or NOT_AN_EXAM.search(said) and not ref or NOT_AN_EXAM.search(said) and ne.MEDICINE.search(said)):
                        start = at
                        out.append(Claim(" ".join(sent[at:a + len(part)].split()).strip(" ,;:"), fams, eyes, n, named=one and not scoped, scoped=scoped or one, sure=scoped or one or ref, but=_real(but or lead)))
                    held = ""
                    at = b + 1
                elif part.strip() and _claim(f"{whole} unchanged") and not SAME.search(whole):       # "Slit lamp exam, dilated exam, unchanged", "Right eye: unchanged"
                    if out and out[-1].at == n and _claim(f"unchanged {part}") and not _scope(part)[2] and not _scope(part)[3] and not sr.sides(part):
                        out[-1] = _with(out[-1], quote=" ".join(sent[start:a + len(part)].split()).strip(" ,;:"))      # "unchanged, compared to last visit"
                    else:
                        held = whole
                elif part.strip():
                    before, held, at = before + part, "", b + 1
                if but:
                    break
        said = sent
    return tuple(out)


def _real(but: str) -> str:
    """The exception, unless it is none of the exam's: "exam unchanged other than pressure"."""
    but = but.strip(" .,;")
    return "" if _quiet(EXCEPT.sub("", but, count=1)) else but


def _with(c: Claim, **more) -> Claim:
    return Claim(**{**{k: getattr(c, k) for k in Claim.__dataclass_fields__}, **more})


def is_claim(text: str, quote: str) -> bool:
    """Is this quote one of these statements? Then it is asked about here, with its lines, and nowhere else."""
    q = " ".join(quote.split()).strip(" .,;:")
    return bool(q) and any(q == c.quote or q in c.quote and SAME.search(q) for c in claims(text))


def whole(text: str, sentence: str) -> bool:
    """Is this sentence nothing but "unchanged"? What else it says is not answered by the lines."""
    return any(not c.but and _quiet_rest(sentence.replace(c.quote, " ", 1)) for c in claims(text) if c.quote in " ".join(sentence.split()))


def _quiet_rest(words: str) -> bool:
    return not re.search(r"\w", words) or _quiet(words)


def _full(note: dict, k: str) -> bool:
    return bool(str(note.get(k) or "").strip())


def _open(c: Claim, note: dict, last: Last | None) -> set:
    """The fields this statement still leaves empty."""
    empty = {k for k in c.cells if not _full(note, k)}
    if not c.sure and len(empty) < len(c.cells):                              # "No changes." beside a dictated exam: about something else
        return set()
    if c.named:                                                              # "discs stable": that field, whatever is on file
        return empty
    if last and (last.fields or last.out):
        return empty & (last.fields.keys() | last.out.keys())
    half = all(2 * sum(_full(note, f"{f}_{e.lower()}") for f in c.families) >= len(c.families) for e in c.eyes)
    written = any(v and ne.SURE_SAME.search(str(v)) and (sr.family(k) in ne.WHOLE or re.search(r"\bexam", str(v), I)) for k, v in note.items())
    return set() if half or written else empty


def _left(c: Claim, note_model, text: str) -> str:
    """The exception behind "unchanged except", if the note does not hold it."""
    if not c.but:
        return ""
    said = EXCEPT.sub("", c.but, count=1).strip(" .,;")
    if not said:
        return ""
    if any(q and (q in c.but or said in q) for q in sf.lost(text, note_model)):
        return said
    st = next((s for s in ne.read(text) if s.same and s.exceptions and c.quote in s.sentence), None)
    note = note_model.model_dump()
    if st:
        return said if any(ne._lost(x, note) for x in st.exceptions) else ""
    return said if sf.lost(f"{said}.", note_model) or not sf.read(f"{said}.", True) else ""


def exceptions(text: str, findings) -> list[str]:
    """What stands in this question already as "except ...": no other question quotes it again."""
    return [c.but for c in claims(text) if _left(c, findings, text)]


def questions(text: str, findings, last: Last | None = None) -> list[sr.Item]:
    """The one question about all of these statements. Its words do not depend on what is on file, so an answer to it stays an answer."""
    note = findings.model_dump()
    todo = [c for c in claims(text) if _open(c, note, last) or _left(c, findings, text)]
    if not todo:
        return []
    said = " and ".join(dict.fromkeys(f"\"{c.quote}{', ' + c.but if c.but else ''}\"" for c in claims(text)))
    return [("uncertain", FIELD, f"Exam: {said} was dictated. Nothing is copied from the last visit by itself")]


def _structures(words: str) -> set:
    """What these words are about, by name, by finding or by disease."""
    words = re.sub(r"\b(?:contact|spectacle|progressive|bifocal|scleral) lens(?:es)?\b", " ", words, flags=I)
    return {f for f in ne._named(words)} | {f for *_, fams in ne._hits(words) for f in fams} | set(ne._diseased(words)) | set(_scope(words)[0])


def _quiet(words: str, known: str = "", judged: bool = False) -> bool:
    """Is this surely about something else than the exam? Every word is known, and one of them says what it is about."""
    low = " ".join(words.lower().replace("’", "'").split())
    if _FINDING_NOW.search(low) or re.search(r"\b(?:no|without) (?:any )?(?:drusen|cataracts?|glaucoma)\b", low):
        return False
    bare = re.sub(r"[^a-z0-9'-]+", " ", _DOSE.sub(" ", ne.ANY_MED.sub(" drops ", low)))
    toks = {t.strip("-'") for t in bare.split()} - {""}
    known = CHANGE.sub(" ", known)
    return toks <= _KNOWN | (_DISEASES if judged else set()) | set(re.findall(r"[a-z]+", known)) and bool(toks & (_TOPIC | _DISEASES) or toks & set(known.split()) or "20/" in low)


def _treats(words: str) -> bool:
    """A drug, an injection or a return visit, in the assessment or the plan, and no grade or change beside it."""
    return bool(ne.ANY_MED.search(words) or cov.RETURN.search(words) or re.search(r"\binject\w*|\bback in\b", words, I)) and not _FINDING_NOW.search(words) and not CHANGE.search(words)


def _only(words: str) -> tuple[tuple, set] | None:
    """"Just the right eye.", "slit lamp that is": these words say how far "unchanged" goes, and nothing else. (the structures, the eyes)"""
    fams, left, _, _ = _scope(words)
    eyes = sr.sides(words)
    if not (fams or eyes) or set(re.findall(r"[a-z0-9'+/.]+", sr.SIDE.sub(" ", left))) - FILL - _ABOUT - {"."}:
        return None
    return fams or ne.WHOLE, eyes or {"OD", "OS"}


def _today(text: str, mine: tuple, last: Last | None = None) -> tuple[dict, list[str], bool]:
    """What today's words say against "unchanged": (fields nothing is offered for, with those words; sentences to read beside the lines; no lines at all?).
    Before the words only what is known to matter counts; from the words on everything counts that is not surely about something else (`_quiet`, `_PLAN_LINE`)."""
    shut, beside, none, spans = {}, [], False, sr.sentences(text)
    both, was, dx = ("OD", "OS"), last.note if last else "", last.assessment if last else ""

    def close(fams, eyes, why):
        for k in (f"{f}_{e.lower()}" for f in fams or ne.WHOLE for e in eyes or both):
            shut.setdefault(k, why)
    flat = [" ".join(text[s:e].split()) for s, e in spans]
    judged = next((n for n, s in enumerate(flat) if ne.SECTION.match(s)), len(flat))
    plan = next((n for n, s in enumerate(flat) if re.match(r"\W*(?:the )?plan\b", s, I)), len(flat))
    for x in sf.read(text, True):                                             # a finding of today is today's, whether the note holds it or not; the assessment only names the disease
        q = " ".join(x.quote.split())
        if q and x.aside != "all" and (fams := set(x.families) & set(ne.WHOLE)) and not is_claim(text, x.quote) and any(q in s for s in flat[:judged]):
            close(fams, x.eyes, q)
    at = {c.at for c in mine}
    first = min(at)
    the_rest = any(ne.ELSE.search(c.quote.lower()) for c in mine)
    for n in range(len(flat)):
        sent = words = flat[n]
        for c in mine:                                                        # what else its sentence says; the exception goes by itself
            if c.at == n:
                if c.but:
                    close(_structures(c.but), sr.sides(c.but), c.but)
                    if c.but in words:
                        words = words.replace(c.but, " ", 1)
                words = words.replace(c.quote, " ").strip(" .,;:")
        there, told = n in at, beside.append
        if NOT_TODAY.search(sent) and there or there and HE_SAYS.search(words):          # "The exam was stable at the last visit.", "..., she tells me"
            none = True
            told(sent)
            continue
        if cond := cov.CONDITION.search(words):                               # "return sooner if it gets worse"
            if n >= plan or not there and n not in {x + 1 for x in at}:
                words = words[:cond.start()]
        words = " ".join(BESIDE.sub(" ", NO_CHANGE.sub(" ", words)).split()).strip(" .,;:")
        words = re.sub(r"^(?:and|so|then|but)\b\W*", "", words, flags=I) if there else words
        if not (re.search(r"[a-z]", words, I) or _CUP.search(words)) or not _CUP.search(words) and set(re.sub(r"[^a-z ]", " ", words.lower()).split()) <= {"assessment", "plan", "impression"} or set(words.lower().split()) <= {"and", "so", "then", "however", "well", "okay", "ok", "otherwise", "overall", "assessment", "plan"}:
            continue
        eyes, fams, near = sr.sides(words), _structures(words), there or n - 1 in at or n - 2 in at and WITHDRAWN.search(words)
        ops = [(rx, f) for rx, f in _OPS if rx.search(words) and not (ne.PLANS.search(words) or cov.REFERRAL.search(words) or sr.NOW.search(words) or re.search(r"\bdiscuss\w*|\bcandidate\b|\brisks?\b", words, I))]
        # --- the words are taken back, are somebody else's, or go less far
        if n >= first and OF_THE_EXAM.search(words) or near and re.match(r"\W*(?:nope|nah|no)\W*$", words, I):
            none = True
            told(sent)
        elif (there or n - 1 in at) and not ne.ANY_MED.search(words) and (only := _only(words)):
            if out := [f for f in ne.WHOLE if f not in only[0]]:
                close(out, (), sent)
            close((), {"OD", "OS"} - only[1], sent) if only[1] < {"OD", "OS"} else None
            told(sent)
        elif near and WITHDRAWN.search(words) and not ne.SECTION.match(words) and not _quiet(words):
            if fams or eyes:
                close(fams, eyes, sent)
            elif not _PLAN_LINE.match(re.sub(r"^\W*(?:sorry|actually|well|no)\W+", "", words, flags=I)):
                none = True
            told(sent)
        # --- an operation: known to the last visit's note, it changed nothing since
        elif ops:
            iol = [f for rx, f in ops if "lens" in f]
            long_ago = re.search(r"\byears? ago\b|\b(?:history of|h/o)\b", words, I) or any(last and int(y) < int(last.on[:4]) for y in re.findall(r"\b(?:19|20)\d\d\b", words))
            if RECENT.search(words) or not long_ago and not all(rx.search(was) for rx, _ in ops):
                close([f for _, fs in ops for f in fs], eyes, sent)
                told(sent)
            if iol:                                                           # the lens is checked against the words on file (lines)
                for e in eyes or both:
                    shut.setdefault(f"iol_{e.lower()}", sent)
        elif n < first and not there:                                         # --- before the words: only what is known to matter
            if (CHANGE_THERE if fams else CHANGE).search(words) and not (ne.MEDICINE.search(words) or cov.RETURN.search(words) or NOT_THE_EYE.search(words) or ne._a_test(words) and not (CHANGE.search(words) or ne._hits(words))):
                if fams:
                    close(fams, eyes, sent)
                told(sent)
            elif RETINA_SAW.search(words) or re.search(r"\b(?:surger\w+|operat\w+|laser\w*)\b", words, I) and not (ne.PLANS.search(words) or re.search(r"\bno\b|\bdiscuss|\bhere for\b", words, I)) or _CUP.search(words) and not NOT_AN_EXAM.search(words):
                told(sent)
            elif n + 1 == first and not any(c.scoped for c in mine if c.at == first) and not WELL.search(words):
                told(sent)                                                    # "Pressures 16 and 17. Same as last visit."
            elif the_rest and (eyes or fams or _FINDING_NOW.search(words)) and not (NOT_AN_EXAM.search(words) or WELL.search(words) or _quiet(words)):
                if fams:                                                      # "Collarettes both eyes. Otherwise unchanged.": that was the exam of today
                    close(fams, eyes, sent)
                told(sent)
        elif n >= plan or n >= judged and not ne.SECTION.match(sent) and (_PLAN_LINE.match(words) or _treats(words)):          # --- the plan: what is no plan
            corrects = re.match(r"\W*(?:sorry|actually|correction|wait|oh|forgot|i forgot|one more|also,? (?:the|there))\b", words, I)
            if _CUP.search(words) or corrects and not _quiet(words) or not _PLAN_LINE.match(words) and (fams or eyes or re.search(r"\bexam\w*", words, I)) and not _treats(words) or fams and CHANGE.search(words) and not re.search(r"\b(?:chang\w*|new|return|call|precautions?|risks?)\b", words, I):
                if fams and not ne.PLANS.search(words):
                    close(fams, eyes, sent)
                told(sent)
        elif n >= judged:                                                     # --- the assessment: the same diseases as last time are no news
            if not _quiet(re.sub(r"^\W*(?:the )?(?:assessment|impression|a/p|diagnos[ie]s)\b\W*", "", words, flags=I), dx, True):
                if fams and CHANGE_THERE.search(words):
                    close(fams, eyes, sent)
                told(sent)
        elif not (_quiet(words) or _PLAN_LINE.match(words) and not (fams or eyes or _FINDING_NOW.search(words)) or re.search(r"\b(?:inject\w*|laser|slt|yag|prp|lpi)\b", words, I) and sr.NOW.search(words) and not WITHDRAWN.search(words)):
            fams = fams or (("optic_nerve",) if _CUP.search(words) else ())   # --- beside or behind the words: everything else
            if fams:
                close(fams, eyes, sent)
            told(sent)
        if re.search(r"\b(?:pseudophak|aphak|pc ?iol|iol)\w*", words, I):
            for e in eyes or both:
                shut.setdefault(f"iol_{e.lower()}", sent)
        # --- what could not be looked at
        if ne.NO_VIEW.search(words) or ne.UNDILATED.search(words) or ne.ONE_EYE.search(words):
            close(fams or (ne.BACK if ne.UNDILATED.search(words) else ()), eyes, sent)
            told(sent)
        elif PARTLY.search(words) and n < plan and not DONE_DILATED.search(words):
            if re.search(r"\bdilat|\bdriv|\bno drops", words, I):
                close(ne.BACK, eyes, sent)
            told(sent)
        if (n + 1 in at or there) and THEIRS.search(words) or n - 1 in at and (ne.THAT_WAS.search(words) or THEIRS.search(words)) or there and (RETINA_SAW.search(words) or ne.THAT_WAS.search(words)):
            none = True
            told(sent)
    if sf.MIXED_UP.search(text):
        none = True
    return shut, list(dict.fromkeys(beside)), none


def _careful(instead):
    """A fault in here must not lose a dictation or stop a signature: it is logged, and instead(...) is the answer: nothing offered, nothing said to be known."""
    def around(f):
        @functools.wraps(f)
        def g(*a, **k):
            try:
                return f(*a, **k)
            except Exception as exc:
                log.error("unchanged.%s: %s", f.__name__, logsafe.error(exc))
                return instead(*a, **k)
        return g
    return around


@_careful(lambda text, *_: {"lines": [], "rest": [], "out": [], "last": None})
def lines(text: str, findings, last: Last | None, asked=()) -> dict:
    """asked: the fields other questions are about: a press here must not answer them. What one press may file, and what stands beside it: {"lines", "rest", "last", "out"}. Empty when there is no exam on file."""
    note, mine = findings.model_dump(), claims(text)
    out: dict = {"lines": [], "rest": [], "out": [], "last": {"on": last.on, "provider": last.provider} if last else None}
    first = []
    if not mine:
        return out
    for c in mine:                                                            # the exception, in today's words
        if words := _left(c, findings, text):
            got, rest = sf.lines(f"{words}.", findings, sf.lost(f"{words}.", findings))
            first += got
            out["rest"] += rest or ([] if got and not re.search(r"[,;]|\b(?:and|also|plus)\b", words) else [words])
    shut, beside, none = _today(text, mine, last)
    out["rest"] += [b for b in beside if b not in out["rest"]]
    wanted = [k for k in FIELDS if any(k in _open(c, note, last) for c in mine)]
    if last and last.amended:
        out["rest"] += [f"The visit of {on} was corrected later: {a}" for on, a in last.amended]
        none = True
    cells = {}
    iol = re.compile(r"\b(?:p?c?iol|pseudophak\w*|implant|aphak\w*|pco|capsul\w*)\b", I)
    for k in wanted if last else ():
        if sr.family(k) == "lens" and f"iol_{k[-2:]}" in shut and k in last.fields and not iol.search(last.fields[k]["words"]):
            out["out"].append({"structure": "lens", "eye": sr.eye_of(k), "why": f"today: \u201c{shut[f'iol_{k[-2:]}'].rstrip('.')}\u201d", "was": last.fields[k]["words"]})
            continue
        if any(x["structure"] == sr.family(k) and (x["eye"] in (sr.eye_of(k), "OU") or sr.eye_of(k) in (x.get("eyes") or ())) for x in first):
            continue                                                          # today's words for it stand on top
        if k in asked:
            out["out"].append({"structure": sr.family(k), "eye": sr.eye_of(k), "why": "today: there is a question about it", "was": (last.fields.get(k) or {}).get("words")})
        elif k in shut:
            out["out"].append({"structure": sr.family(k), "eye": sr.eye_of(k), "why": f"today: \u201c{shut[k].rstrip('.')}\u201d", "was": (last.fields.get(k) or {}).get("words")})
        elif k in last.out:
            out["out"].append({"structure": sr.family(k), "eye": sr.eye_of(k), "why": last.out[k], "was": last.was.get(k)})
        elif not none:
            cells[k] = last.fields[k]
    for f in ne.WHOLE:
        a, b = cells.get(f"{f}_od"), cells.get(f"{f}_os")
        if a and b and a == b:
            out["lines"].append({"structure": f, "eye": "OU", **a})
        else:
            out["lines"] += [{"structure": f, "eye": e, **x} for e, x in (("OD", a), ("OS", b)) if x]
    out["lines"] = first + out["lines"]
    for x in [x for x in out["out"] if x["eye"] == "OS"]:                     # said of both eyes: one line
        if (od := {**x, "eye": "OD"}) in out["out"]:
            out["out"][out["out"].index(od)]["eye"] = "OU"
            out["out"].remove(x)
    return out


def _copied(ai_findings, text: str, findings, last: Last | None) -> dict:
    """The fields of this note that stand there word for word as in the last exam, that no draft filed, and that "unchanged" covers: name -> the words."""
    mine = claims(text)
    if not (last and mine):
        return {}
    a, note = ai_findings.model_dump(), findings.model_dump()
    same = {k: str(note[k]).strip() for k in FIELDS if not a.get(k) and _full(note, k) and str(note[k]).strip() in (last.was.get(k), (last.fields.get(k) or {}).get("words"))}
    before = {**note, **{k: None for k in same}}                              # "No changes." beside a dictated exam asked nothing: nothing was taken over
    return {k: w for k, w in same.items() if any(k in _open(c, before, last) for c in mine)}


@_careful(lambda *_: {})
def taken(ai_findings, text: str, findings, last: Last | None) -> dict:
    """The fields of this note that are the last exam's words, taken over because the physician said "unchanged": name -> the day they were described.
    Worked out from the note itself: whoever changes a word owns the finding from then on."""
    copied = _copied(ai_findings, text, findings, last)
    if not copied or last.amended:
        return {}
    shut, _, none = _today(text, claims(text), last)
    return {} if none else {k: last.fields[k]["since"] for k, w in copied.items() if k in last.fields and w == last.fields[k]["words"] and k not in shut}


@_careful(lambda *_: ("Copied from the last exam: this could not be checked. Please compare the exam with today's.", {}))
def doubtful(ai_findings, text: str, findings, last: Last | None) -> tuple[str, dict] | None:
    """Words of the last exam that stand in this note although something speaks against them by now: a correction of that visit, an operation written down since,
    "undilated today" added after the press. (the question, the fields with their words)"""
    copied, ok = _copied(ai_findings, text, findings, last), taken(ai_findings, text, findings, last)
    odd = {k: w for k, w in copied.items() if k not in ok}
    if not odd:
        return None
    shut, beside, none = _today(text, claims(text), last)
    why = [f"The visit of {on} was corrected later: {a}" for on, a in last.amended] or list(dict.fromkeys([*(last.out[k] for k in odd if k in last.out), *(f"today: {shut[k]}" for k in odd if k in shut), *(beside if none else ())]))
    names = "; ".join(f"{WORDS.get(sr.family(k), sr.family(k))}, {IN[sr.eye_of(k)]}: {w}" for k, w in odd.items())
    return f"Copied from the last exam: the note says what it said on {last.on} ({names}), but something speaks against it: {' | '.join(why)}", odd


# ---------- the last exam, from the chart ----------

def _since(field_: str, words: str, note: dict | None, day: str) -> str:
    """The day these words were really described: a visit that took them over itself says so."""
    return ((note or {}).get("unchanged") or {}).get(field_) or day


def judge(visits: list[dict], given: list[dict], days: set | None = None) -> Last | None:
    """visits: the signed visits before this one, newest first: {"id", "on", "provider", "findings", "note" (content), "amended": [text]}. given: treatments done
    ({"code", "name", "eye", "on"}). The exam is the newest one that holds any finding; nothing older is mixed into it. days: every day this patient has a signed visit of."""
    days = days if days is not None else {str(v["on"]) for v in visits}
    v = next((v for v in visits if any(_full(v["findings"], k) for k in FIELDS)), None)
    if not v:
        return None
    out = Last(str(v["id"]), str(v["on"]), v.get("provider") or "")
    newer = visits[:visits.index(v) + 1]
    out.amended = [(str(x["on"]), a) for x in newer for a in x["amended"]]
    content = v["note"] or {}
    said = content.get("findings") or {}
    out.note = " ".join([*(str(w) for w in {**said, **v["findings"]}.values() if w), *(str(o.get("title") or "") for o in content.get("orders") or []), *(str(p.get("description") or "") for k in ("procedures", "icd10_codes") for p in (content.get("billing") or {}).get(k) or []),
                         *(f"{g['name']} {g['code'] or ''}" for g in given if str(g["on"]) < out.on)]).lower()
    out.assessment = str(said.get("assessment_text") or v["findings"].get("assessment_text") or "").lower()
    ordered = [(o.get("title") or "", o.get("eye") or "") for x in newer for o in ((x["note"] or {}).get("orders") or [])]
    for k in FIELDS:
        if not _full(v["findings"], k):
            continue
        words, fam, eye = STILL.sub("", str(v["findings"][k]).strip()), sr.family(k), sr.eye_of(k)
        out.was[k] = str(v["findings"][k]).strip()
        if not words:                                                         # "unchanged", and from what nobody can say
            out.out[k] = "says no more than that"
            continue
        since = _since(k, words, v["note"], out.on)
        if since != out.on and since not in days:                             # two people shared this chart when it was taken over: that day was the other one's
            out.out[k] = f"it was described on {since}, and this chart has no visit of that day"
            continue
        if old := [(str(x["on"]), a) for x in visits[len(newer):] if str(x["on"]) >= since for a in x["amended"]]:
            out.amended += [a for a in old if a not in out.amended]
        op = next((g for g in given if str(g["on"]) >= out.on and (g["eye"] or eye) in (eye, "OU", "NA") and fam in _changes(g["code"], g["name"])), None)
        plan = next((t for t, e in ordered if (eye in sr.sides(t) if sr.sides(t) else e in (eye, "OU", "NA", "")) and any(rx.search(t) and fam in f for rx, f in _OPS)), None)
        if op:
            out.out[k] = f"{op['name']} on {op['on']}"
        elif plan:
            out.out[k] = f"ordered since: {plan}"
        elif m := OF_THAT_DAY.search(re.sub(r"\bno new\b", "", words, flags=I)):
            out.out[k] = f"\u201c{m[0]}\u201d speaks of that day"
        else:
            out.fields[k] = {"words": words, "since": since}
    return out


def _changes(code: str | None, name: str | None) -> tuple:
    if code in OPERATION:
        return OPERATION[code]
    hit = [f for rx, f in _OPS if rx.search(f"{code or ''} {name or ''}")]
    return tuple({x for f in hit for x in f}) if hit else ne.WHOLE          # an operation nobody here knows may have changed anything


# the last exam to read on the page, pupils and the rest included
SHOWN = (*FIELDS, "pupils_od", "pupils_os", "eom", "visual_fields_od", "visual_fields_os")


def last_exam(conn, visits: list[dict]) -> dict | None:
    """The last signed exam as it stands in its note, for the "Last visit" box. visits: main.context's earlier visits, newest first."""
    from . import audit
    ids = [v["encounter_id"] for v in visits]
    if not ids:
        return None
    rows = {r["encounter_id"]: r for r in conn.execute(f"SELECT encounter_id, {', '.join(SHOWN)} FROM clinical_findings WHERE encounter_id = ANY(%s)", (ids,)).fetchall()}
    v = next((v for v in visits if any(_full(rows.get(v["encounter_id"]) or {}, k) for k in FIELDS)), None)
    if not v:
        return None
    note = audit.read(conn, "notes", conn.execute("SELECT note_id, content FROM notes WHERE encounter_id = %s AND kind = 'signed' ORDER BY version DESC LIMIT 1", (v["encounter_id"],)).fetchall(), "note_id")
    row, since = rows[v["encounter_id"]], (note[0]["content"].get("unchanged") if note else None) or {}
    told = lambda x: [a["text"] for a in x.get("amendments") or [] if a.get("text") and not a.get("glasses")]  # noqa: E731
    earlier = [f"Visit of {x['date_of_service']}: {t}" for x in visits if x is not v and str(x["date_of_service"]) in since.values() for t in told(x)]          # the words come from there
    return {"encounter_id": v["encounter_id"], "on": v["date_of_service"], "provider": v["provider"], "findings": {k: row[k] for k in SHOWN if _full(row, k)},
            "since": since, "amended": told(v) + earlier}


@_careful(lambda *_: None)
def _judged(*found) -> Last | None:
    return judge(*found)


def on_file(conn, e, text: str) -> Last | None:
    """The last signed exam before this visit, read only when "unchanged" was said (every look at a chart is logged)."""
    from . import audit, join_charts
    if not claims(cov.physician_words(text)):
        return None
    if not e or join_charts.mixed_up(conn, e["patient_id"], "provider"):               # two people shared this chart, and nobody has gone through it since
        return None
    with audit.again(conn):                                                          # every save of the draft asks again
        found = history(conn, e, audit)
    return _judged(*found)


def history(conn, e, audit) -> tuple[list[dict], list[dict], set]:
    """What `judge` reads: the signed visits before this one that count, newest first (the last one with an exam, those after it, and the ones its
    findings were taken over from), every treatment on the chart, and the days of all signed visits."""
    pid = e["patient_id"]
    cols = ", ".join(f"f.{k}" for k in FIELDS)
    rows = conn.execute(f"SELECT e.encounter_id, e.date_of_service, u.full_name AS provider, f.assessment_text, {cols} FROM encounters e JOIN users u ON u.user_id = e.provider_id LEFT JOIN clinical_findings f ON f.encounter_id = e.encounter_id "
                        "WHERE e.patient_id = %s AND e.encounter_id <> %s AND e.status IN ('signed', 'billed') AND (e.date_of_service < %s OR (e.date_of_service = %s AND e.signed_at < coalesce(%s, now()))) "
                        "ORDER BY e.date_of_service DESC, e.signed_at DESC NULLS LAST", (pid, e["encounter_id"], e["date_of_service"], e["date_of_service"], e["signed_at"])).fetchall()
    n = next((n for n, r in enumerate(rows) if any(_full(r, k) for k in FIELDS)), None)
    if n is None:
        return [], [], set()

    def read(some):
        ids = [r["encounter_id"] for r in some]
        return audit.read(conn, "notes", conn.execute("SELECT note_id, encounter_id, kind, content FROM notes WHERE encounter_id = ANY(%s) AND kind IN ('signed', 'amendment') ORDER BY version", (ids,)).fetchall(), "note_id") if ids else []
    notes = read(rows[:n + 1])
    signed = next((x["content"] for x in notes if x["encounter_id"] == rows[n]["encounter_id"] and x["kind"] == "signed"), None) or {}
    from_ = min((str(d) for d in (signed.get("unchanged") or {}).values()), default="9999")
    older = [r for r in rows[n + 1:] if str(r["date_of_service"]) >= from_]          # a correction of the visit where the words were first said counts as well
    notes += read(older)
    used = audit.read(conn, "encounters", [*rows[:n + 1], *older], "encounter_id")
    given = audit.read(conn, "treatments", conn.execute("SELECT treatment_id, code, name, eye, done_on FROM treatments WHERE patient_id = %s AND removed_at IS NULL", (pid,)).fetchall(), "treatment_id")
    return [{"id": r["encounter_id"], "on": r["date_of_service"], "provider": r["provider"], "findings": {k: r[k] for k in (*FIELDS, "assessment_text")},
             "note": next((x["content"] for x in notes if x["encounter_id"] == r["encounter_id"] and x["kind"] == "signed"), None),
             "amended": [x["content"].get("text") or "" for x in notes if x["encounter_id"] == r["encounter_id"] and x["kind"] == "amendment" and not {"glasses", "billing_codes"} & x["content"].keys()]} for r in used], \
        [{"code": g["code"], "name": g["name"], "eye": g["eye"], "on": g["done_on"]} for g in given], {str(r["date_of_service"]) for r in rows}
