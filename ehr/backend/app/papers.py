"""Two papers that are no letters to doctors (migration 061, the words that ask for them: paper_words.py).

"Write a work note for two days", "do the prior auth for Eylea, right eye" ended as a bare task, and somebody wrote the paper by hand. Now signing writes it, the signing window has one line
for it, and the front desk gets one task to print it. This app sends nothing.

A note for work or school: the patient was here, the days and the limits the physician named, and nothing else. No diagnosis, drug or finding is ever read for it (`_work` takes nothing from the
chart but the name and the day). Days that nobody said are asked for, in the window or by the front desk; they are never guessed.

The facts for the insurer: the rows of the chart about one drug or treatment and one eye, each with its day, as they stood when the visit was signed. It argues nothing, and names what is not on
the chart. The staff copy the insurer's own form from it.
"""
import datetime as dt
import hashlib
import logging
import re
from typing import Literal
from uuid import UUID

from fastapi import Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, cds, coding, coverage, db, diagnoses, imaging, join_charts, letters, logsafe, may_have, own_plans, own_words, paper_words, plan_lines, said_findings, scribe_review as sr, told, told_meds
from .main import FRONT, _task, app, conn_for

log = logging.getLogger("ehr.papers")
ASK = letters._ASK                                                   # "Ask the physician first: "
EYES = paper_words.EYES
KINDS = {"oct_macula": "OCT of the macula", "oct_nerve": "OCT of the optic nerve", "fundus_photo": "Photo of the retina", "visual_field": "Visual field test"}
NAME_DAYS = 90                                                       # a note for work with the old name on it: after that nobody needs another one
ANSWER_DAYS = 14                                                     # then the front desk asks the insurer
BLOCKED = "This chart may hold two people: its lists have not been gone through since two charts were separated. No sheet can be made from it until that task is closed."

_named = lambda *names: frozenset().union(*(cds.NAMES[n] for n in names if n in cds.NAMES))                # noqa: E731
_RETINA = _named("anti vegf", "ozurdex", "iluvien", "yutiq", "triesence", "xipere", "susvimo", "syfovre", "izervay")
_PRESSURE = _named(*(d for _, members in may_have.KINDS for d in members)) | _named("durysta", "idose")
_DRY = _named("restasis", "xiidra", "miebo", "tyrvaya", "cequa", "vevye", "tryptyr")
# the same substance in another form is another medicine: a cortisone cream is no implant, Chantix no nose spray for dry eye, Lumify no pressure drop
_ONLY = {"triamcinolone": r"triesence|xipere|intravitreal|suprachoroidal|injection|implant", "dexamethasone": r"ozurdex|intravitreal|implant", "fluocinolone": r"iluvien|yutiq|retisert|intravitreal|implant",
         "varenicline": r"tyrvaya|nasal|nose", "cyclosporine": r"restasis|cequa|vevye|klarity|ophthalmic|drops?|emulsion|0?\.\d+ ?%"}
_NOT = {"brimonidine": r"lumify|mirvaso|0?\.0\d|0?\.33|gel|cream", "pilocarpine": r"vuity|qlosi|salagen|1\.25|0?\.4 ?%|tablets?|\bmg\b", "timolol": r"tablets?|\bmg\b", "betaxolol": r"tablets?|kerlone|\bmg\b"}
PURPOSES = [("injections and implants for the retina", _RETINA), ("medicines that lower the pressure", _PRESSURE), ("medicines for dry eye", _DRY)]
_WHY = re.compile(r"\b(?:stop\w*|switch\w*|chang\w+|fail\w*|respon\w+|non-?respon\w+|inadequate\w*|insufficient\w*|suboptimal\w*|refractory|resistan\w+|persist\w+|despite|recur\w*|intoleran\w+|tolerat\w*|allerg\w+|react\w+|side effects?|burn\w*|sting\w*|instead|no longer|worse\w*|"
                  r"didn't|did not|without (?:effect|improvement)|not (?:working|effective|enough|controlled)|poor\w*|incomplete\w*|discontinu\w+|"
                  r"well|good|great|excellent|better|improv\w+|stable|stabili\w+|dry|quiet|control\w*|resolv\w+|benefit\w*|helps?|helped|helping|works?|working|worked|effective)\b", re.I)


def _long(d) -> str:
    d = dt.date.fromisoformat(str(d)[:10])
    return f"{d:%A}, {d:%B} {d.day}, {d.year}"


def _short(d) -> str:
    d = dt.date.fromisoformat(str(d)[:10])
    return f"{d:%b} {d.day}, {d.year}"


def label(p) -> str:
    return f"Note for {p['whom']}" if p["kind"] == "work" else f"Facts for the insurer: {p['drug']}" + (f", {EYES[p['eye']]}" if p["eye"] in EYES else "")


def lines(p, name: str, visit) -> list[str]:
    """Every sentence of the note for work or school, but for its heading and the signature. It reads nothing but the days and limits of its own row."""
    out = [f"{name} was seen at this clinic on {_long(visit)}."]
    if p["days"] == "dates":
        a, b = p["starts"], p["ends"]
        out.append(f"Please excuse {name} from {p['whom']} " + (f"on {_long(a)}." if a == b else f"from {_long(a)} to {_long(b)}, both days included."))
    if back := paper_words.BACK_TODAY in p["limits"]:
        out.append(f"{name} can return to {p['whom']} on {_long(visit)}.")
    limits = [x for x in p["limits"] if x != paper_words.BACK_TODAY or not back]
    return out + ([f"Limits: {'; '.join(limits)}."] if limits else [])


def _says(p) -> str | None:
    """What the signing window says about it, in one line."""
    if p["kind"] == "insurer":
        return None
    if not p["days"]:
        return "; ".join(p["limits"]) + "." if p["limits"] else None
    when = ("No days off" if p["limits"] else "Only that the patient was here") if p["days"] == "visit only" else f"Excused on {_long(p['starts'])}" if p["starts"] == p["ends"] else f"Excused from {_long(p['starts'])} to {_long(p['ends'])}, both days included"
    return when + "." + (f" {'; '.join(p['limits'])}." if p["limits"] else "")


def _key(p) -> str:
    """The paper and what it will say: another length than the one on the screen is another line."""
    what = [p[k] for k in ("kind", "whom", "days", "starts", "ends", "limits", "drug", "eye", "need", "doubt")]
    return f"{p['kind']}:{p['whom'] or p['drug'].lower()}:{hashlib.sha256(repr(what).encode()).hexdigest()[:8]}"


_ITSELF = re.compile(r"\b(?:work(?! ?up)\w*|school|class|gym|job|note|excus\w*|slip|sorry|actually|rather|mean|meant|correction|wait|instead|never ?mind|cancel\w*|scratch|disregard|forget|on second thought|make (?:it|that)|duty|auth\w*|insur\w*|restrict\w*|lifting|time off|days? off|(?:be|is|stay) (?:off|out|home)|too|as well)\b", re.I)
_SOME_DAY = re.compile(paper_words._DAYS.pattern + r"|\b(?:not|no,|don'?t|if|unless|(?:she|he|they) (?:can|may|will|should))\b", re.I)


_KNOWN = own_plans._SIG | own_plans._FORM | frozenset("continue start begin refill keep using use both right left ou od os in the her his to of a an as before with".split()) - frozenset("total least max maximum off on wait until".split())
_ON_DAY = re.compile(rf"\W*(?:please )?(?:return|rtc|recheck|follow[ -]?up|come back|(?:see|bring) (?:her|him|them|patient|pt)(?: back)?)(?: on)? {paper_words._DATE}(?P<for> for [\w ]+)?\W*", re.I)
_A_DAY = re.compile(r"\b(?:once|twice|\w+ times?) (?:a|per|each) day\b|\b(?:daily|nightly)\b", re.I)
_COURSE = re.compile(r"\W*(?:for|then|x|until gone|until finished|taper\w*|every|once|twice|daily|nightly|at|as needed|prn|q\d*h?|bid|tid|qid|qhs)\b", re.I)
_SOONER = re.compile(r"\W*(?:or )?(?:sooner|earlier|as needed|prn)(?: (?:if|for|with) (?:needed|necessary|worse|worsening|any (?:problems?|changes?|concerns?)|(?:the )?(?:symptoms|vision|pain|redness) (?:is |are |gets? )?(?:worse|worsens?|changes?|drops?|returns?)|new symptoms|pain|problems|flashes|floaters))?\W*", re.I)
_VISIT_FOR = frozenset("return rtc back see again for next injected injection inject given gave done today now repeat".split())
_JOB = r"(?:work|school|class|gym|sports|practice)"
_OFF_BEFORE = re.compile(rf"(?<!been )(?<!was )(?<!were )\b(?:(?:off|out|home|out of|off of) (?:from )?{_JOB}|(?:he|she|they|him|her|patient|pt)(?:'s| is| will be)? (?:(?:should|can|must|to|will|needs? to) )*(?:(?:be|stays?|remains?) )?(?:off|out|home)|stay (?:off|out|home)"
                         rf"|(?:no|miss|cannot|can't) (?:go to |attend )?{_JOB}|(?:return|goes? back|going back|returns?|back) (?:to|at) {_JOB}) (?P<long>(?:until|till|through|thru|for|on|in) (?:the )?(?:next |a |an )?\w+(?: (?:days?|weeks?|months?))?)\b", re.I)
_LATER = re.compile(rf" (?:(?:in|every) {paper_words._NUM} (?:to {paper_words._NUM} )?(?:weeks?|months?)|next (?:visit|week|month))\b", re.I)
# whole known sentences that change no paper; to allow another one, add it whole
_SAID_ALSO = re.compile(r"\W*(?:(?:no|avoid) (?:contacts?|contact lens(?:es)?|contact lens wear|(?:eye )?make ?up|(?:eye )?rubbing)(?: (?:for|until) [\w ]{1,20})?|(?:do not|don't) (?:share (?:towels|pillows?|pillow ?cases?|make ?up|drops)|rub (?:the |her |his )?eyes?|wear (?:contacts|contact lenses|make ?up)[\w ]{0,20})|"
                        r"(?:cultures? (?:was |were )?(?:sent|taken|done)|interpreter (?:was )?used|(?:corneal )?foreign body (?:was )?removed(?: today)?|sutures? (?:was |were )?removed(?: today)?|(?:eye )?shield at (?:night|bedtime)|wash (?:your |her |his )?hands(?: often| frequently)?)|"
                        r"(?:please )?(?:call|come back|return|go to the (?:er|emergency room))(?: (?:us|the office|right away|immediately|sooner))? (?:if|for|with) (?:any |the |her |his )?(?:new |more |worse |worsening |increased )?(?:vision|pain|flashes|floaters|redness|discharge|symptoms|curtain|light sensitivity|swelling|problems?|questions|concerns)"
                        r"(?: (?:drops?|changes?|gets? worse|worsens?|or [\w ]{1,20}))?|(?:patient|she|he|they|mom|mother|dad|father|family|parents?|wife|husband) (?:agrees?|understands?|understood|agreed|verbali[sz]ed? understanding|is comfortable|are comfortable)(?: (?:with|of|to) (?:the |this )?plan)?|"
                        r"(?:and |then |we will |will )*dilate(?: (?:both eyes|ou|her|him|then|next (?:time|visit)))?|(?:continue |start )?areds ?2?(?: vitamins?| supplements?)?(?: (?:once|twice) (?:a day|daily)| daily| bid)?|(?:all )?questions (?:were )?answered|(?:risks|benefits|alternatives|plan|findings|diagnosis|precautions)(?:,? (?:and )?(?:risks|benefits|alternatives))* (?:were |was )?(?:discussed|reviewed|explained)|thanks|thank you)\W*", re.I)
_GOES_ON = re.compile(rf"\W*(?:continue|keep(?: using)?|refill)\b (?P<what>[\w' .%-]+?) (?:in )?(?:the )?(?P<eye>{'|'.join(('right eye', 'left eye', 'od', 'os'))})\W*", re.I)


def _calm_part(p: dict, part: str, after_drug: bool) -> bool | None:
    """One part of a sentence between commas and "and". True only if every word of it is understood: "Return Friday" is, "he can go back then" is not."""
    s = re.sub(r"\s+(?:if (?:no|not) (?:better|improved|improving)(?: (?:in|after) \w+ (?:days?|weeks?))?|if needed|as needed|prn)$", "", part.strip(" .,;:"), flags=re.I)
    if not re.search(r"\w", s) or _SOONER.fullmatch(s) or _SAID_ALSO.fullmatch(s):
        return True
    drugs, sides = cds.read(s).ingredients, sr.sides(s)
    mine = cds.read(p["drug"] or "").ingredients
    if p["kind"] == "insurer":
        rivals = (drugs - mine) & next((m for _, m in PURPOSES if mine & m), frozenset())
        if rivals and p["eye"] in ("OD", "OS") and (m := _GOES_ON.fullmatch(s)) and sides and p["eye"] not in sides and not drugs & mine:
            return True                                          # another drug goes on in the other eye
        if drugs & mine and not rivals and sides and sides == {p["eye"]} and not re.search(r"\b(?:stop|discontinue|d/?c|hold|taper|last|until|off)\b", s, re.I) and all(w.lower() in _KNOWN | _VISIT_FOR for w in re.findall(r"[^\s,.;:()/]+", _LATER.sub(" ", re.sub(own_plans._UNIT, " ", _without_drugs(s)))) if not cds.read(w).ingredients):
            return True                                          # "Eylea right eye in 4 weeks."
        if rivals or drugs & mine:                               # another drug for the same thing, or this one once more: perhaps the paper should be about that
            return None
    if (m := _ON_DAY.fullmatch(s)) and all(w.lower() in told._VISIT_WORDS for w in (m["for"] or "").split()):
        return None if p["kind"] == "insurer" and sides else True
    if p["kind"] == "work" and paper_words._LIMITS.search(s):
        return None                                              # "and no driving"
    rows = told.rows(s)
    if rows and all(r["list"] in ("orders", "medications", "follow_up") for r in rows):
        return None if p["kind"] == "insurer" and sides and any(r["list"] == "follow_up" for r in rows) else True      # "Return in 4 weeks for both eyes."
    if (drugs or own_words.drugs_said(s)) and not own_plans.unknown(own_plans.Row.model_construct(list="medications", name=s, sig="", eye=None)) or after_drug and _COURSE.match(s):
        left = [w for w in re.findall(r"[^\s,.;:()/]+", re.sub(own_plans._UNIT, " ", _without_drugs(s))) if w.lower() not in _KNOWN]
        return None if left else True
    if drugs and not [w for w in re.findall(r"[^\s,.;:()/]+", re.sub(own_plans._UNIT, " ", _without_drugs(s))) if w.lower() not in _KNOWN]:
        return True
    s = _LATER.sub("", s).strip() if p["kind"] == "work" else s                 # "PRP OS in 2 weeks"
    if not own_plans.unknown(own_plans.Row.model_construct(list="orders", title=own_plans._ONE_EYE.sub(" ", s) if p["kind"] == "work" else s, eye=None)) and (work := plan_lines._work(s)) and (work.re is plan_lines.TEST or work.re is plan_lines.SURGERY and p["kind"] == "work"):
        return True                                              # "Biometry today both eyes."
    if not _SOME_DAY.search(_A_DAY.sub(" ", s)) and not own_plans.unknown(own_plans.Row.model_construct(list="plan", text=s)) and not (p["kind"] == "insurer" and sides and not re.search(r"\b(?:tears|compress(?:es)?|scrubs?|hygiene)\b", s, re.I)):
        return True                                              # general advice
    return None


def _without_drugs(s: str) -> str:
    for a, b, _ in sorted(own_words._drugs(s), reverse=True):
        s = f"{s[:a]} {s[b:]}"
    return s


# ---------- a sentence that only describes an eye ----------
# What names a part of the eye, a finding, a complaint, a measurement or a test ...
_AN_EXAM = frozenset("""lid lids lash lashes conjunctiva conj sclera cornea corneas chamber chambers iris lens lenses vitreous macula maculas nerve nerves disc discs disk vessels vessel periphery peripheries pupil pupils angle angles capsule retina gonioscopy
    vision va acuity pressure pressures pressure's iop oct topography pachymetry thickness field fields motility drusen edema fluid hemorrhage hemorrhages flare cell cells hypopyon hyphema kp abrasion ulcer infiltrate chalazion scar tear tears hole holes microaneurysms
    neovascularization retinopathy wrinkling guttata synechiae apd rapd cup cups cupping implant iol cystic opacity foreign wound rust telangiectasia bump injection pain headaches headache distortion burning redness floaters flashes blurry gritty glare asthma a1c sugars sugar
    membrane lattice detachment precipitates complications complication cataract cataracts laser optic sensitivity complaints allergic glaucoma keratoconus wearer steroid
    yag capsulotomy slt lpi prp panretinal iridotomy amd occlusion""".split())
# ... and the words that may stand beside it. Every word of the sentence must be one of these: an unknown one ("drive", "home", "back", "it", "he can") leaves the paper open as before.
_BESIDE_EXAM = said_findings.KNOWN | _AN_EXAM | frozenset("""is are was looks has have shows show showed done performed today now still here also there the a an her his he she's of in on at to from by as about than but very more few some small large trace slight
    right left both eyes eye od os ou normal clear quiet deep flat dry white healthy pink sharp good fine better worse stable unchanged same improved improving improvement resolved resolving nearly almost new old mild moderate severe intermediate early late dense she he patient so full narrow
    anterior superior inferior nasal temporal superiorly inferiorly nasally temporally superotemporally inferotemporally superonasally inferonasally central peripheral subretinal intraretinal epiretinal retinal vitreoretinal cortical nuclear sclerosis arcuate
    nonproliferative proliferative diabetic macular posterior detached change changes compared last visit time year millimeters mm microns o'clock seconds breakup spots pointed firm swollen red painful complaints visual problems mother father has glaucoma suspect
    without tolerated tolerating well went smoothly smooth lasers yag capsulotomy slt lpi prp panretinal iridotomy injected needle burr removed slit lamp success successfully implant size layer fiber because body band confirms only down up less center inside
    evening morning worse since yesterday light rays halos doing great comfortable slept treatment under control controlled uncontrolled wet amd equal reactive response steroid dilated photos scan results minimally slightly much metal feeling none there have been okay gone complaints contact wearing slept so use used visual pocket scleral completed post lesion allergic allergy heart block keratoconus takes confirmed sulfa penicillin latex we performed assessment impression branch central vein ocular milligrams defect superior post intravitreal trabeculoplasty""".split()) - frozenset("back home off out".split())
# What is told of earlier says nothing about the days of a note written today. "One week" and "four days" alone may.
_EARLIER = re.compile(rf"\b(?:(?:{paper_words._NUM}|a few|several) (?:days?|weeks?|months?|years?) ago|(?:since|than|from|like|as)(?: her| his| the)? (?:yesterday|last (?:visit|time|week|month|year|exam))|last (?:visit|time|exam)|(?:post[ -]?op )?day (?:one|1)\b(?! off)|(?:one|an|\d) hours? (?:later|after))\b", re.I)
_NUMBER = re.compile(r"\d+(?:\.\d+)?[+%]?|\d+/\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|over|plus", re.I)
_WENT_WELL = re.compile(r"\W*(?:(?:this |it |the \w+ )?went (?:smoothly|well|fine)|(?:no|done without|without)(?: any)? (?:complications?|problems?)|(?:she |he |patient |both )?(?:is )?tolerat(?:ed|ing) (?:it |them |the \w+ )?(?:very )?well|(?:it is |pain is )?(?:nearly |almost |much |slowly )?(?:gone|improving|improved|resolved|resolving|responding|regressing)|"
                        r"stable(?: on (?:treatment|drops))?|(?:un)?controlled|severe|mild|moderate|assessment|(?:she |he |patient )?slept well|(?:good|poor) sugar control|medications? reviewed|new glasses prescription given|no surgery for now|(?:she is |he is |patient is )?doing (?:well|great|fine)(?: on (?:drops|treatment|day one))?|less than last time|follow[ -]?up (?:only )?(?:as needed|(?:only )?if it (?:comes back|recurs))|"
                        r"keep the a ?1 ?c under \w+|with steroid response|(?:urgently |sooner )?if new symptoms|(?:message|letter) to (?:her |his |the )?(?:primary care|referring)(?: doctor| physician)?)\W*", re.I)
# "See me in six months with a visual field.", "We'll see her back in eight weeks for another injection.": ours, whatever its days. "Back in six weeks." by itself may be work or school.
_COMES_BACK = re.compile(rf"\W*(?:(?:and|then|please|we'll|we will|i'll|i will|let's) )*(?P<verb>(?:see|bring) (?:me|you|us|her|him|them|(?:the )?patient|pt)|return|rtc|come back|back|follow[ -]?up|recheck|pressure check|(?<=then )(?=in ))(?: back| again)*(?P<what> for [\w -]+?)? ?in (?:about )?{paper_words._NUM}(?: (?:to|or) {paper_words._NUM})? (?:day|week|month|year)s?(?P<more> (?:for|with|to) [\w -]+)?\W*", re.I)
_COMES_FOR = told._VISIT_WORDS | frozenset("visual and another results result go over preop pre-op it if again next".split())
# how often a drop is taken, the next step of a taper
_HOW_OFTEN = re.compile(rf"\W*(?:(?:and|then) )*(?:once|twice|{paper_words._NUM} times) (?:a day|daily)(?: for (?:the next )?{paper_words._NUM} (?:day|week|month)s?)?(?:,? (?:and )?then stop)?\W*", re.I)


# Words that make a remark of it that may be about the paper ("The abrasion is large, so four.", "Only today because of the pain.", "Also the left macula now.").
_MAY_CHANGE = re.compile(r"\b(?:so|because|due to|since (?!surgery|the surgery|injection|the injection|last|yesterday)|only|also|(?<!about the )same|instead|one more|two more|\w+ is the \w+ one|not)\b", re.I)
_OF_A_NOTE = re.compile(r"\bfrom\b|^\W*(?:to|since)\b|\bcontact\b(?! lens)|\blight\b(?! (?:flash\w*|rays?|halos?|perception|sensitiv\w+))(?<!to light)|\b(?:morning|evening|today|tomorrow|now)\W*$|\bfull\b(?! (?:to|fields?|motility|range|thickness|ou|od|os|both|eoms?|scatter))(?<!fields full)(?<!field full)(?<!motility full)", re.I)
_DONE_TODAY = re.compile(r"\b(?:done|performed|given|injected|removed|completed|normal|clear|taken|better|worse|improved|same|reviewed|flat|quiet|stable|dry)(?: (?:in|on|of|the|right|left|both|eyes?|od|os|ou))* (?:today|now)\W*$|\b(?:is|are|was|were) \w+(?: \w+)? (?:today|now)\W*$", re.I)
# a number that is surely a measurement: "2+", "20/40", "0.4", "35 %", "3 mm", "3 plus", or behind what is measured ("Pressure is 24 on the right and 16 on the left.")
_MEASURED = re.compile(r"\b(?:20|6)/\d+\b|\d+(?:\.\d+)?\s*(?:\+|%)|\b\d*\.\d+\b|\b(?:\d+|one|two|three|four|trace) (?:to (?:\d+|two|three|four) )?(?:plus\b|mm\b|millimeters?\b|microns?\b|cells?\b|seconds?\b|degrees?\b|shots?\b|small\b|o'?clock\b|over \w+\b|percent\b|hours? (?:later|after)\b|(?:\w+ )?(?:holes?|tears?|hemorrhages?|drusen|scars?|infiltrates?|spots?|floaters?|sutures?|kps?|microaneurysms?)\b)|\b(?:at|to) (?:\d+|\w+) o'?clock\b", re.I)
_MEASURES = re.compile(r"\b(?:pressures?(?:'s)?|iops?|thickness|pachymetry|cups?|disc|a ?1 ?c|ratio|vision|va|acuity|schirmer|sugars?|gonioscopy|grade|stage|breakup|size|oct)\b", re.I)


def _plain_numbers(s: str) -> bool:
    """Every number is a measurement. "Pain is severe, three." and "To 1/9" are none."""
    s = _MEASURED.sub(" ", s)
    first = next((m for m in re.finditer(rf"\b(?:\d[\d/.]*|{paper_words._NUM})\b", s, re.I) if m[0].lower() not in ("a", "an", "the")), None)
    if not first:
        return True
    m = _MEASURES.search(s)
    return bool(m) and m.start() < first.start() and not re.search(r"\d/\d", s) and not re.search(r"[,;]\s*(?:\d+|\w+)\W*$", s[first.start() - 2:] if first.start() > 2 else s)


# what is normal in the other eye, and what is found there where the paper's drug or treatment does nothing, change no paper about this one
_FINE = frozenset("normal clear quiet flat dry healthy white deep round reactive intact stable unchanged pink sharp good fine open full patent attached".split())
_ITS_PLACE = [(_RETINA, None, r"macula\w*|retina\w*|fluid|edema|drusen|hemorrhages?|cystic|oct|amd|wet|neovascular\w*|exudates?|occlusion|thickness|vision|va|acuity|diabetic|retinopathy|microaneurysms|membrane"),
              (_PRESSURE, "slt|trabeculectomy", r"pressures?(?:'s)?|iops?|angles?|nerves?|discs?|disk|cups?|cupping|fields?|glaucoma|gonioscopy|oct|thickness"),
              (_DRY, None, r"corneas?|tears?|conjunctiva|conj|lids?|dry|staining|breakup|schirmer|vision|redness|burning"),
              (frozenset(), "cataract", r"lens\w*|cataracts?|vision|va|acuity|glare|cortical|nuclear|sclerosis|dense"), (frozenset(), "bleph|ptosis|botox", r"lids?|lash\w*|fields?|vision|spasm\w*"),
              (frozenset(), "yag", r"capsules?|lens\w*|implant|iol|opacity|vision|va|acuity|glare"), (frozenset(), "vitrectomy", r"vitre\w+|retina\w*|macula\w*|membrane|hemorrhages?|detach\w+|holes?|tears?|vision|va|oct|fluid|floaters"),
              (frozenset(), "cross|link", r"corneas?|keratoconus|topography|thickness|vision|va|acuity|pachymetry")]


def _other_eye_is_fine(p: dict, sentence: str) -> bool:
    """Said of another eye than the paper's: is it surely no reason to have the paper for that eye? Normal findings and bare numbers of a measurement are none, nor is a finding elsewhere in the eye."""
    s = sentence
    if re.search(r"\b(?:no longer|\w+ one|new|now|too)\b", s, re.I) or not said_findings.STRUCTURE.search(s) and not _MEASURES.search(s):
        return False
    s = re.sub(r"\b(?:no|without) (?:(?:sub|intra|epi)?(?:retinal|macular|corneal|active|vitreous) )*(?!longer|change|so)\w+(?:,? (?:or|no) (?:(?:sub|intra|epi)?(?:retinal|macular|corneal|active|vitreous) )*\w+)*", " ", s, flags=re.I)      # "no edema", "no fluid or hemorrhage"
    words = [w for w in re.findall(r"[a-z']+", re.sub(r"\b(?:right|left|both) eyes?\b|\b(?:right|left|both|od|os|ou)\b", " ", s.lower()))]
    said = s != sentence or any(w in _FINE or _NUMBER.fullmatch(w) or w in _NUMBERS for w in re.findall(r"[\w+/-]+", s.lower()))      # "Macula left eye." says nothing of it
    if said and all(w in _FINE or w in ("is", "are", "the", "and", "in", "on", "of", "to", "at", "she", "he", "has", "eye", "eyes", "was", "as", "with", "today", "done", "nerve", "fiber", "layer", "plus", "over", "none", "by", "confrontation", "light", "for", "equal", "distance", "near", "correction", "mm", "microns", "about") or said_findings.STRUCTURE.fullmatch(w) or _MEASURES.fullmatch(w) or w in _NUMBERS for w in words):
        return True
    mine = cds.read(p["drug"] or "").ingredients
    place = next((rx for drugs, name, rx in _ITS_PLACE if mine & drugs or name and re.search(name, p["drug"] or "", re.I)), None)
    return bool(place) and not re.search(rf"\b(?:{place})\b", s, re.I)


_NUMBERS = frozenset("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty hundred".split())


def _comes_back(p: dict, sentence: str) -> bool:
    m = _COMES_BACK.fullmatch(sentence.replace("\u2019", "'"))
    more = m and f"{m['what'] or ''} {m['more'] or ''}".split()
    return bool(m) and all(w.lower().strip("-") in _COMES_FOR for w in more) and not (p["kind"] == "insurer" and sr.sides(sentence)) and (bool(more) or bool(re.match(r"see|bring|return|rtc|follow|recheck|pressure", m["verb"] or "", re.I)))


def _only_an_exam(p: dict, sentence: str) -> bool:
    """"Macula OS normal.", "Pressure is 24 on the right and 16 on the left.", "SLT performed left eye today, no complications." behind a paper. An insurer's paper is about one drug and one eye: the disease
    of the other eye ("Wet AMD left eye."), an eye by itself ("Left eye.") and a treatment given to it still leave it open."""
    if _WENT_WELL.fullmatch(sentence):
        return p["kind"] == "work" or not re.search("steroid", sentence, re.I)
    if _MAY_CHANGE.search(sentence) or p["kind"] == "work" and (_OF_A_NOTE.search(_DONE_TODAY.sub("", sentence)) or not _plain_numbers(sentence)):
        return False
    if p["kind"] == "insurer" and re.search(r"\b(?:inject\w*|treat\w*|steroids?|allerg\w+|implants?)\b", sentence, re.I):
        return False
    s = _EARLIER.sub(" ", sentence)
    mine = cds.read(p["drug"] or "").ingredients
    related = mine | next((m for _, m in PURPOSES if mine & m), frozenset())
    drug = False
    if p["kind"] == "work" or not cds.read(s).ingredients & related:
        t = " ".join(w for w in _without_drugs(s).split() if w.lower().strip(".,;") not in cds.NAMES)      # "Avastin injected in the right eye today."
        s, drug = t, p["kind"] == "work" and re.findall(r"\w+", t) != re.findall(r"\w+", s)
    words = [w.strip("-'") for w in re.findall(r"[\w'./+%-]+", re.sub(r"\b(\d+)(?:st|nd|rd|th)\b", r"\1", s.lower().replace("\u2019", "'").replace("o'clock", "oclock"))) if w.strip("-'.")]
    words = [w.strip(".") for w in words]
    if not (drug or any(w in _AN_EXAM for w in words)) or not all(w in _BESIDE_EXAM or w == "oclock" or _NUMBER.fullmatch(w) for x in words for w in x.split("-") if w):
        return False
    if re.search(rf"\b{paper_words._NUM} (?:to {paper_words._NUM} )?(?:days?|weeks?|months?|years?|hours?)\b", s, re.I):
        return False
    if p["kind"] == "work" or not sr.sides(sentence) - {p["eye"]}:
        return True
    return not re.search(r"\b(?:assessment|impression)\b", s, re.I) and _other_eye_is_fine(p, s)


def _calm(p: dict, sentence: str) -> bool | None:
    """Is this, said behind a paper, surely about something else (True), about the paper (False), or is that not known (None)? "Start Monday." may be the note's; "Start timolol, left eye." is not.
    A sentence that begins like a visit or a prescription may end with the paper ("Return Friday, he can go back then."), so every part of it has to be a known kind in every word."""
    if p["kind"] == "insurer" and paper_words._LIMITS.fullmatch(sentence.strip(" .")):
        return True                                              # "No heavy lifting for a week.": nothing an insurer is told
    if _ITSELF.search(sentence):
        return False
    sentence = re.sub(r"(?<=\d) percent\b", "%", sentence)
    if _SAID_ALSO.fullmatch(sentence.strip()) or p["kind"] == "work" and _HOW_OFTEN.fullmatch(sentence) or _comes_back(p, sentence) or _only_an_exam(p, sentence):
        return True
    if re.search(r"\b(?:only|but) (?:if|when|once|after)\b", sentence, re.I):
        return False
    known = [_calm_part(p, sentence, False) if not re.search(r"[,;]\s*\w", sentence) else None]
    if not known[0]:
        known, drug = [], False
        for x in re.split(r"[,;]|\b(?:and|then)\b", sentence):
            known.append(_calm_part(p, x, drug))
            drug = drug or bool(own_words.drugs_said(x))
    if not all(known) and p["kind"] == "insurer" and p["eye"] in ("OD", "OS") and sr.sides(sentence) - {p["eye"]} and re.search(r"\b(?:fluid|edema|swollen|wet|leak\w*|bleed\w*|worse|retina\w*|macula\w*)\b", sentence, re.I):
        return False                                             # "Right eye retina normal, left retina wet."
    return True if all(known) else None


def read(text: str | None, day) -> list[dict]:
    """paper_words.read, and whatever is said behind a request that may change it leaves it open: "Work note for two days. ... Sorry, three days.", "Prior auth for Eylea right eye. Left eye too."
    `doubt` = those words. They are shown, and the days or the eye are asked for; which of two lengths counts is nobody's guess."""
    text, found = text or "", paper_words.read(text, day)
    if not found:
        return []
    spans = sorted(x for p in found for x in p["spans"])
    rest = text
    for a, b in spans:
        rest = rest[:a] + " " * (b - a) + rest[b:]
    out = []
    for p in found:
        after = rest[max(b for _, b in p["spans"]):]
        behind, more = (after.split("\n", 1) + [""])[:2]
        parts = [x for a, b in sr.sentences(behind) for x in ([behind[a:b]] if _calm(p, behind[a:b]) else re.split(r"[,;]|\b(?:and|then)\b", behind[a:b])) if re.search(r"\w", x)] + more.split("\n")
        about = {"list": "plan", "text": p["said"]}
        if p["kind"] == "insurer" and p["eye"] in ("OD", "OS"):
            about["eye"] = p["eye"]
        words = told.against([about], "\n".join(x.strip() for x in parts if re.search(r"\w", x)), lambda x: _calm(p, x))      # noqa: B023
        if p["kind"] == "work" and p["days"] and not words:       # "He is off until Monday. Work note for two days."
            before = rest[:min(a for a, _ in p["spans"])]
            words = next((behind[a:b].strip() for behind in before.split("\n") for a, b in sr.sentences(behind) if (m := _OFF_BEFORE.search(behind[a:b])) and m["long"].lower() not in p["said"].lower()), None)
        out.append({**p, "doubt": words and words.strip(" .") + "."})
    return out


def wanted(conn, encounter, plan: str | None, follow_up: str | None, orders, draft) -> list[dict]:
    """The papers signing writes unless the physician takes them off. `need`: 'days' | 'eye' = nobody has said it, or something said afterwards may change it (`doubt`).
    `why` 'dictation': only the dictation asks for it, the note does not."""
    day = encounter["date_of_service"]
    found = [{**p, "why": "note"} for p in read(plan, day)]
    for p in paper_words.read(follow_up, day) + [{**p, "eye": p["eye"] or (o.eye if p["kind"] == "insurer" and o.eye in EYES else None)} for o in orders for p in paper_words.read(o.title, day)]:
        for q in found:                                          # the plan did not say the eye, the order's own box does
            if paper_words.same(p, q) and p["eye"] and not q["eye"] and not q["doubt"]:
                q["eye"] = p["eye"]
        if not any(paper_words.same(p, q) for q in found):
            found.append({**p, "doubt": None, "why": "note"})
    f = draft["content"].get("findings") or {}
    drafted = paper_words.read("\n".join([str(f.get("plan_text") or ""), str(draft["content"].get("follow_up") or ""), *(str(o.get("title") or "") for o in draft["content"].get("orders") or [])]), day)
    for p in read(coverage.physician_words(draft["transcript"] or ""), day):
        if mine := [q for q in found if paper_words.same(p, q)]:
            for q in mine:                                       # taken back in words the note does not hold; where the physician wrote other days since, the note counts
                if not q["doubt"] and all(p[k] == q[k] for k in ("days", "starts", "ends", "eye")):
                    q["doubt"] = p["doubt"]
        else:                                                    # the physician took the words out of the note: only offered
            found.append({**p, "said": None, "why": "dictation", "off": any(paper_words.same(p, q) for q in drafted)})
    shared = any(p["kind"] == "insurer" for p in found) and join_charts.mixed_up(conn, encounter["patient_id"], "provider")
    out = []
    for p in found:
        need = "eye" if p["kind"] == "insurer" and (p["doubt"] or not p["eye"]) else "days" if p["kind"] == "work" and (p["doubt"] or not (p["days"] and p["sure"])) else None
        row = {k: p[k] for k in ("kind", "whom", "days", "starts", "ends", "limits", "drug", "eye", "why")}
        row |= {"eye": None} if need == "eye" else {"days": None, "starts": None, "ends": None} if need == "days" else {}
        out.append({**row, "key": _key({**row, "need": need, "doubt": p["doubt"]}), "label": label(row), "said": letters._words(p["said"])[:600] or None, "off": p.get("off", False), "need": need, "says": _says(row),
                    "doubt": letters._words(p["doubt"])[:300] or None,
                    "urgent": p.get("urgent", False), "heard": need == "days" and not p["doubt"] and bool(p["said"] and paper_words._DAYS.search(p["said"])),      # a length was said, but not one that is sure: the window quotes `said`
                    "blocked": BLOCKED if shared and p["kind"] == "insurer" else None})
    seen = {}
    for p in out:                                                # two requests that read alike and are both open are one line
        seen.setdefault(p["key"], p)
    return list(seen.values())


def _filled(p: dict, days, starts, ends, eye, visit) -> dict:
    """The paper with what a person said about it."""
    p = dict(p)
    if days and p["kind"] == "work":
        if days == "dates" and not (starts and ends and starts <= ends and visit - dt.timedelta(days=14) <= starts and ends <= visit + dt.timedelta(days=paper_words.LAST)):
            raise HTTPException(422, f"write the first and the last day; the last one is at most {paper_words.LAST} days after the visit")
        if days == "visit only" and (starts or ends):
            raise HTTPException(422, "only the visit: no days")
        p |= {"days": days, "starts": starts, "ends": ends, "need": None}
    if eye and p["kind"] == "insurer":
        p |= {"eye": eye, "need": None}
    return p


def going(some: list[dict], seen: paper_words.Seen | None, visit) -> list[dict]:
    """What signing writes. 409 if the window showed other papers than the note asks for now. Without a window (`seen` None) what was asked for is written."""
    if seen is None:
        return [p for p in some if not p["off"]]
    if set(seen.shown) != {p["key"] for p in some} or any(c.key not in seen.shown for c in seen.on):
        raise HTTPException(409, {"code": "medication_list_changed", "message": "The notes and papers for this visit changed while the signing window was open, so nothing was signed. Press Review & sign again."})
    on = {c.key: c for c in seen.on}
    return [_filled(p, c.days, c.starts, c.ends, c.eye, visit) for p in some if (c := on.get(p["key"]))]


def write(conn, pid, encounter_id, p, corrects=None, ask: str | None = None, because: str | None = None) -> UUID:
    """One paper and the front desk's task to print it. `ask`: why the physician has to be asked first."""
    need = p.get("need")
    if not ask and need:
        ask = (f"Something said afterwards may change it: \u201c{p['doubt']}\u201d" if p.get("doubt") else "It is not clear for how long." if p.get("heard") else "Nobody has said for how long." if need == "days" else "Nobody has said for which eye.") + \
            (" Ask the physician, and write the days on the paper." if need == "days" else " Ask the physician, and choose the eye on the paper.")
        if p.get("said"):
            ask += f" The note says: \u201c{p['said']}\u201d"
    detail = ask or ("Something on it was corrected after the first one had gone. Print this one and give it to whoever has the first." if corrects else
                     f"The note says: \u201c{p['said']}\u201d" if p.get("said") else "The physician asked for it when dictating the visit.")
    if p["kind"] == "insurer":
        detail += " Fill in the insurer's own form from it."
    task = _task(conn, pid, encounter_id, "letter", (ASK if ask else "") + ("Corrected: " if corrects else "") + label(p), p["eye"] if p["eye"] in ("OD", "OS", "OU") else None, "frontdesk", detail=detail, urgent=bool(p.get("urgent")))
    days = None if need == "days" else p["days"]
    conn.execute("INSERT INTO papers (clinic_id, patient_id, encounter_id, task_id, kind, whom, days, starts, ends, limits, drug, eye, said, corrects, because) VALUES (current_clinic(), %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                 (pid, encounter_id, task, p["kind"], p["whom"], days, p["starts"] if days == "dates" else None, p["ends"] if days == "dates" else None, p["limits"], p["drug"], p["eye"], (p.get("said") or "")[:600] or None, corrects, because))
    return task


# ---------- the pages ----------

def _head(conn, encounter_id) -> dict:
    e = conn.execute("SELECT e.patient_id, e.date_of_service, e.signed_at, greatest(e.date_of_service, e.signed_at::date) AS as_of, p.first_name, p.last_name, p.dob, p.insurance_payer_id, p.insurance_member_id, "
                     "u.full_name AS physician, u.npi, c.name AS clinic, c.address_line, c.city, c.state, c.zip, c.phone FROM encounters e JOIN patients p USING (patient_id, clinic_id) "
                     "JOIN users u ON u.user_id = e.provider_id JOIN clinics c ON c.clinic_id = e.clinic_id WHERE e.encounter_id = %s", (encounter_id,)).fetchone()
    place = " ".join(x for x in (e["city"] and e["city"] + ",", e["state"], e["zip"]) if x)
    return {**e, "clinic_address": ", ".join(x for x in (e["address_line"], place, e["phone"]) if x)}


def _versioned(out: dict) -> dict:
    return {**out, "version": hashlib.sha256(repr({**out, "date": None}).encode()).hexdigest()[:16]}


def _members(name: str) -> frozenset:
    """The substances of a drug as it was written down, without those that this form of it is not used for in the eye."""
    return frozenset(i for i in cds.read(name).ingredients if (i not in _ONLY or re.search(rf"\b(?:{_ONLY[i]})", name, re.I)) and not (i in _NOT and re.search(_NOT[i], name, re.I)))


def _product(name: str | None) -> str:
    """The product without its strength: "Eylea 2 mg" is "eylea", "Eylea HD" and "Eylea 8 mg" are "eylea hd"."""
    s = " ".join(re.sub(r"\d+(?:\.\d+)? ?(?:mg|mcg|ml|%)(?:/[\d.]+ ?ml)?", " ", (name or "").lower()).split())
    return s + " hd" if re.search(r"\b8 ?mg\b", name or "", re.I) and "hd" not in s.split() else s


def _purpose(drug: str) -> tuple[str, frozenset] | None:
    asked = _members(drug)
    if drug in ("SLT", "Trabeculectomy"):
        return PURPOSES[1]
    return next(((name, members) for name, members in PURPOSES if asked and asked & members), None)


def facts(conn, p) -> dict:
    """The rows for one drug or treatment, as they stood on the day the visit was signed."""
    e = _head(conn, p["encounter_id"])
    pid, as_of = e["patient_id"], e["as_of"]
    visits = conn.execute("SELECT encounter_id, date_of_service AS day FROM encounters WHERE patient_id = %s AND status IN ('signed', 'billed') AND date_of_service <= %s ORDER BY date_of_service, created_at", (pid, e["date_of_service"])).fetchall()
    notes = audit.read(conn, "notes", conn.execute("SELECT note_id, encounter_id, version, kind, content, created_at::date AS written FROM notes WHERE encounter_id = ANY(%s) AND (kind = 'signed' OR kind = 'amendment' AND NOT content ?| ARRAY['billing_codes', 'glasses']) "
                                                   "ORDER BY version", ([v["encounter_id"] for v in visits],)).fetchall(), "note_id")
    billed = {n["encounter_id"]: n["codes"] for n in conn.execute("SELECT encounter_id, content -> 'billing_codes' AS codes FROM notes WHERE encounter_id = ANY(%s) AND kind = 'amendment' AND content ? 'billing_codes' ORDER BY version",
                                                                  ([v["encounter_id"] for v in visits],))}      # the physician changed the codes with the biller: these are ALL codes of the visit since then
    signed = {n["encounter_id"]: n["content"] for n in notes if n["kind"] == "signed"}
    amended = [(v["day"], n) for v in visits for n in notes if n["encounter_id"] == v["encounter_id"] and n["kind"] == "amendment"]
    corrected = {n["encounter_id"] for _, n in amended}
    given = audit.read(conn, "treatments", conn.execute("SELECT treatment_id, name, eye, drug, done_on FROM treatments WHERE patient_id = %s AND removed_at IS NULL AND done_on <= %s ORDER BY done_on, name, eye", (pid, as_of)).fetchall(), "treatment_id")
    listed = audit.read(conn, "medications", conn.execute("SELECT med_id, name, eye, sig, source, recorded_at::date AS since, stopped_at::date AS until, stopped_reason, use_kind, use_words, use_on FROM medications WHERE patient_id = %s AND NOT coalesce(mistake, false) AND recorded_at::date <= %s "
                                                          "ORDER BY recorded_at, name, eye", (pid, as_of)).fetchall(), "med_id")
    scans = imaging.studies(conn, "s.patient_id = %s AND s.kind <> 'outside_report' AND (s.encounter_id IS NULL OR e.status IN ('signed', 'billed') AND e.date_of_service <= %s)", (pid, e["date_of_service"]))
    purpose, codes = _purpose(p["drug"]), coding.resource(e["date_of_service"])
    asked = cds.read(p["drug"]).ingredients
    # taken off the problem list as a mistake: a diagnosis signed again since then counts
    mistakes = audit.read(conn, "problems", conn.execute("SELECT problem_id, code, description, eye, ended_at::date AS ended FROM problems WHERE patient_id = %s AND status = 'mistake' AND code IS NOT NULL ORDER BY ended_at", (pid,)).fetchall(), "problem_id")
    missing = [] if e["insurance_payer_id"] else ["No insurer is on file."]
    if e["insurance_payer_id"] and not e["insurance_member_id"]:
        missing.append("No member number is on file.")
    if not e["npi"]:
        missing.append(f"No NPI is on file for {e['physician']}.")
    eyes = []
    for eye in [p["eye"]] if p["eye"] in ("OD", "OS") else ["OD", "OS"]:
        name, x = EYES[eye], eye.lower()
        mine = lambda r: r["eye"] in (eye, "OU", "NA", None)         # noqa: E731, B023
        which = lambda r: "" if r["eye"] == eye else ", both eyes" if r["eye"] == "OU" else ", eye not recorded"      # noqa: E731, B023
        found: dict = {}
        for v in visits:
            own = ((signed.get(v["encounter_id"]) or {}).get("billing") or {}).get("icd10_codes") or []
            if (now := billed.get(v["encounter_id"])) is not None:
                own = [d for d in own if d["code"] in now] + [{"code": c, "description": codes["icd10"][c]} for c in now if c in codes["icd10"] and c not in {d["code"] for d in own}]
            for d in own:
                of = coding.eye(codes, d)
                wrong = next((m for m in mistakes if m["code"] == d["code"] and m["eye"] in (of, eye, "OU", "NA", None) and v["day"] <= m["ended"]), None)
                if wrong and of in (eye, "OU", "NA"):
                    missing.append(f"{wrong['description']} ({d['code']}) was taken off the problem list as a mistake on {_short(wrong['ended'])}: it is left out here.")
                elif of in (eye, "OU") or of == "NA" and re.match(r"H|E(?:08|09|10|11|13)", d["code"]):
                    found.setdefault(d["code"], {"code": d["code"], "name": d["description"], "days": []})["days"].append(v["day"])
        diagnoses = [{"code": d["code"], "name": d["name"], "first": str(min(d["days"])), "last": str(max(d["days"])), "visits": len(d["days"])} for d in found.values()]
        measured = []
        for v in visits:
            f = (signed.get(v["encounter_id"]) or {}).get("findings") or {}
            row = {"sc": f.get(f"va_sc_{x}"), "cc": f.get(f"va_cc_{x}"), "iop": f.get(f"iop_{x}")}
            if any(z not in (None, "") for z in row.values()):
                measured.append({"day": str(v["day"]), **{k: None if z in (None, "") else str(z) for k, z in row.items()}, "corrected": v["encounter_id"] in corrected})
        treated = [{"day": str(t["done_on"]), "text": t["name"] + (f": {t['drug']}" if t["drug"] else ", drug not recorded" if t["name"].lower().startswith("intravitreal injection") else "") + which(t)} for t in given if mine(t)]
        medicines = [m for m in listed if mine(m) and (_members(m["name"]) & purpose[1] if purpose else cds.read(m["name"]).ingredients & asked)]
        tried = [{"text": m["name"] + (f": {letters._words(m['sig'])}" if m["sig"] else "") + (which(m) if m["eye"] != "NA" else ""), "first": str(m["since"]), "first_known": m["source"] != "old system",
                  "last": str(m["until"]) if m["until"] and m["until"] <= as_of else None, "why": letters._words(m["stopped_reason"]) or None if m["until"] and m["until"] <= as_of else told_meds.used(m) if m["use_kind"] and m["use_on"] <= as_of else None} for m in medicines]
        missing += [f"No reason is written for stopping {m['name']}{'' if m['eye'] == 'NA' else ', ' + EYES.get(m['eye'], 'eye not recorded')} ({_short(m['until'])})."
                    for m in medicines if m["until"] and m["until"] <= as_of and not (m["stopped_reason"] or "").strip()]
        before: dict = {}                                        # by the name on file: Eylea and Pavblu are two medicines to an insurer, Eylea and Eylea HD, too
        for t in given:
            for i in sorted(_members(f"{t['name']} {t['drug'] or ''}") & (purpose[1] if purpose else frozenset())) if mine(t) else []:
                before.setdefault((i, _product(t["drug"])), []).append(t)
        said = []
        add = lambda quotes: said.extend(q for q in quotes if q not in said)      # noqa: E731, B023
        for i in sorted(asked):
            add(_quotes(visits, signed, amended, i, eye))
        for (i, product), ts in before.items():
            brand = ts[-1]["drug"]
            if product == _product(p["drug"]):
                continue
            quotes = _quotes(visits, signed, amended, i, eye)
            tried.append({"text": f"{brand}: {len(ts)} time{'s' if len(ts) > 1 else ''}", "first": str(ts[0]["done_on"]), "first_known": True, "last": str(ts[-1]["done_on"]), "why": None})
            add(quotes)
            if not quotes:
                missing.append(f"No reason for changing from {brand}, {name}, was found in the signed notes.")
        for m in medicines:
            for i in sorted(cds.read(m["name"]).ingredients - asked) if purpose else []:
                add(_quotes(visits, signed, amended, i, eye))
        reads = []
        for s in reversed(scans):
            sides = {i["laterality"] for i in s["instances"] if i["status"] == "stored"} or {s["eye"]}
            if not sides & {eye, "OU", "unknown", "NA", None}:
                continue
            taken = (s["study_at"] or s["study_local"] or s["date_of_service"] or s["created_at"])
            taken = taken.date() if isinstance(taken, dt.datetime) else taken
            if taken > as_of:
                continue
            what = KINDS.get(s["kind"], "Scan")
            if s["read_status"] == "current":
                reads.append({"day": str(taken), "what": what + ("" if sides == {eye} else ", both eyes" if sides >= {"OD", "OS"} or "OU" in sides else ", eye not recorded"), "text": letters._words(s["interpretation"])})
            elif s["read_status"] != "resolved_no_images" and s["instances"]:
                missing.append(f"{what} of {_short(taken)}, {name}: no read that counts.")
        reads.sort(key=lambda r: r["day"])
        for rows, none in ((diagnoses, "No signed diagnosis names this eye"), (measured, "No vision or pressure was measured at a signed visit"), (treated, "No treatment is on file"),
                           (tried or not purpose, f"None of the {purpose and purpose[0]} is on file"), (reads, "No read of a scan is on file")):
            if not rows:
                missing.append(f"{none}, {name}.")
        eyes.append({"eye": name, "diagnoses": diagnoses, "measured": measured, "treatments": treated, "tried": tried, "said": sorted(said, key=lambda r: r["day"]), "reads": reads})
    if not purpose:
        missing.append(f"What else is used instead of {p['drug']} is not known to this app: other medicines and treatments that were tried are not listed as such.")
    return {"kind": "insurer", "clinic": e["clinic"], "clinic_address": e["clinic_address"], "date": str(db.today(conn)), "as_of": str(as_of), "patient": f"{e['first_name']} {e['last_name']}", "dob": str(e["dob"]),
            "insurer": e["insurance_payer_id"], "member": e["insurance_member_id"], "physician": e["physician"], "npi": e["npi"], "visit": str(e["date_of_service"]), "drug": p["drug"], "eye": EYES.get(p["eye"]),
            "purpose": purpose and purpose[0], "eyes": eyes, "corrections": [{"day": str(day), "written": str(n["written"]), "text": letters._words(n["content"].get("text"))} for day, n in amended],
            "missing": list(dict.fromkeys(missing))}


_OTHERS = re.compile(rf"\b(?:{paper_words._PERSON}|neighbou?r|cousin|read (?:that|about)|heard|online|someone|people|other patients?|study|studies|trial)\b", re.I)
_NOT_YET = re.compile(r"\b(?:if|unless|would|could|might|may|consider\w*|plan to|will|whether|in case|when|once|should)\b", re.I)


def _of_eye(s: str, ingredient: str, eye: str) -> tuple[str, bool] | None:
    """What this sentence says about the drug in this eye, and whether it names the eye. "Right eye stable, left eye worse on Avastin." says nothing about Avastin in the right eye."""
    sides = sr.sides(s)
    if len(sides) < 2 and "OU" not in sides:
        return (s, not sides) if not sides or eye in sides else None
    if sides == {"OU"}:
        return s, False
    here, now = [], None                                         # two eyes in one sentence: only the parts of this one, each with the eye named last
    for x in re.split(r"[,;]\s*|\s+(?:and|but|while)\s+", s.strip(" .")):
        named = sr.sides(x)
        now = named or now
        if now and (eye in now or "OU" in now) and len(now) == 1:
            here.append(x)
    text = ", ".join(here)
    return (text + ".", False) if ingredient in cds.read(text).ingredients and _WHY.search(text) else None


def _quotes(visits, signed, amended, ingredient: str, eye: str) -> list[dict]:
    """The signed sentences that name this drug beside a word about how it went, for better or worse, or about stopping and changing it; nothing about somebody else, about what may come, or
    about the other eye. `no_eye`: the sentence names none, and the sheet says so."""
    texts = [(v["day"], (signed.get(v["encounter_id"], {}).get("findings") or {}).get(k)) for v in visits for k in ("assessment_text", "plan_text")] + [(day, n["content"].get("text")) for day, n in amended]
    out = []
    for day, text in texts:
        for s in re.split(r"(?<=[.;!?])\s+|\n+", str(text or "")):
            if _WHY.search(s) and ingredient in cds.read(s).ingredients and not _OTHERS.search(s) and not _NOT_YET.search(s) and (of := _of_eye(s, ingredient, eye)):
                out.append({"day": str(day), "text": letters._words(of[0]), "no_eye": of[1]})
    return out


def compose(conn, p) -> dict | None:
    """The page as it reads now; None: something has to be said first (the days, the eye), or the chart may hold two people."""
    if p["kind"] == "work":
        if not p["days"]:
            return None
        e = _head(conn, p["encounter_id"])
        name = f"{e['first_name']} {e['last_name']}"
        return _versioned({"kind": "work", "clinic": e["clinic"], "clinic_address": e["clinic_address"], "date": str(db.today(conn)), "patient": name, "physician": e["physician"], "lines": lines(p, name, e["date_of_service"])})
    if not p["eye"] or join_charts.mixed_up(conn, p["patient_id"], "provider"):
        return None
    return _versioned(facts(conn, p))


ROWS = ("SELECT p.*, t.status AS task_status, t.resolution, t.title LIKE 'Ask the physician first: %%' AND t.status = 'open' AS ask, t.detail AS task_detail, u.full_name AS given_by_name, f.full_name AS filled_by_name, "
        "e.date_of_service, (SELECT g.given_at::date FROM papers g WHERE g.paper_id = p.corrects) AS corrects_given_on FROM papers p JOIN tasks t USING (task_id) JOIN encounters e ON e.encounter_id = p.encounter_id "
        "LEFT JOIN users u ON u.user_id = p.given_by LEFT JOIN users f ON f.user_id = p.filled_by ")


def of_visit(conn, encounter_id) -> list[dict]:
    """For the signed visit: which papers there are and what became of them."""
    rows = audit.read(conn, "papers", conn.execute(ROWS + "WHERE p.encounter_id = %s ORDER BY p.created_at, p.paper_id", (encounter_id,)).fetchall(), "paper_id")
    return [{"paper_id": r["paper_id"], "label": label(r), "says": _says(r), "how": r["how"], "corrects": r["corrects"], "task_status": r["task_status"], "resolution": r["resolution"], "ask": r["ask"],
             "given_on": r["given_at"] and str(r["given_at"].date())} for r in rows]


@app.get("/papers/{paper_id}", dependencies=[Depends(auth.require_role(*FRONT))])
def get_paper(paper_id: UUID, conn=conn_for):
    """The paper to print. One that has gone reads as it went."""
    r = conn.execute(ROWS + "WHERE p.paper_id = %s", (paper_id,)).fetchone()
    if not r:
        raise HTTPException(404, "paper not found")
    audit.read(conn, "papers", [r], "paper_id")
    audit.read(conn, "patients", [r], "patient_id")
    shared = not r["content"] and r["kind"] == "insurer" and join_charts.mixed_up(conn, r["patient_id"], "frontdesk")
    return {**{k: v for k, v in r.items() if k not in ("clinic_id", "given_by", "filled_by")}, "label": label(r), "content": r["content"] or compose(conn, r), "blocked": BLOCKED if shared else None}


class Told(BaseModel):
    """What the physician told the front desk: the days, or the eye. `limits` False: without the limits."""
    model_config = ConfigDict(extra="forbid")
    days: Literal["dates", "visit only"] | None = None
    starts: dt.date | None = None
    ends: dt.date | None = None
    eye: Literal["OD", "OS", "OU"] | None = None
    limits: bool = True


@app.post("/papers/{paper_id}/told", dependencies=[Depends(auth.require_role(*FRONT))])
def paper_told(paper_id: UUID, body: Told, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """The physician was asked: their answer stands on the paper, with who wrote it down, and it can be printed."""
    p = conn.execute("SELECT p.*, t.status AS task_status, t.title, e.date_of_service FROM papers p JOIN tasks t USING (task_id) JOIN encounters e ON e.encounter_id = p.encounter_id WHERE paper_id = %s FOR UPDATE OF p", (paper_id,)).fetchone()
    if not p:
        raise HTTPException(404, "paper not found")
    if p["given_at"] or p["task_status"] != "open":
        raise HTTPException(409, "this paper has already gone or was closed")
    if not p["title"].startswith(ASK) and (p["days"] if p["kind"] == "work" else p["eye"]):
        raise HTTPException(409, "the physician has already said what stands on this paper: a change goes into the note, as a correction")
    if not (body.days if p["kind"] == "work" else body.eye):
        raise HTTPException(422, "say for which days" if p["kind"] == "work" else "say for which eye")
    n = _filled(p, body.days, body.starts, body.ends, body.eye, p["date_of_service"])
    conn.execute("UPDATE papers SET days = %s, starts = %s, ends = %s, eye = %s, limits = %s, filled_by = %s, filled_at = now() WHERE paper_id = %s",
                 (n["days"], n["starts"], n["ends"], n["eye"], n["limits"] if body.limits else [], user["sub"], paper_id))
    conn.execute("UPDATE tasks SET title = left(%s::text || %s::text, 300), eye = %s, detail = concat_ws(E'\n', detail, %s::text) WHERE task_id = %s",
                 ("Corrected: " if p["corrects"] else "", label(n), n["eye"] if n["eye"] in ("OD", "OS", "OU") else None, f"The physician was asked: {_says({**n, 'limits': n['limits'] if body.limits else []}) or EYES[n['eye']]}", p["task_id"]))
    return {"status": "written"}


class Given(BaseModel):
    model_config = ConfigDict(extra="forbid")
    how: Literal["given to the patient", "mailed", "faxed", "sent another way"]
    version: str = Field(max_length=16)          # content.version of the paper that was printed


@app.post("/papers/{paper_id}/given")
def paper_given(paper_id: UUID, body: Given, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """The printed paper has gone: what it said stays on file and the task ends. An insurer's sheet leaves a new one: the insurer still has to answer."""
    p = conn.execute("SELECT p.*, t.title FROM papers p JOIN tasks t USING (task_id) WHERE paper_id = %s FOR UPDATE OF p", (paper_id,)).fetchone()
    if not p:
        raise HTTPException(404, "paper not found")
    if p["given_at"]:
        raise HTTPException(409, "this paper has already been recorded as given")
    if p["title"].startswith(ASK):
        raise HTTPException(409, "ask the physician first, and write down here what they said")
    content = compose(conn, p)
    if not content or content["version"] != body.version:
        raise HTTPException(409, "this paper has changed since it was opened (something on the chart was corrected): print it again")
    if not conn.execute("UPDATE tasks SET status = 'done', done_at = now(), done_by = %s, resolution = %s WHERE task_id = %s AND status = 'open' RETURNING 1",
                        (user["sub"], body.how[0].upper() + body.how[1:] + ".", p["task_id"])).fetchone():
        raise HTTPException(409, "this paper was closed as not given")
    conn.execute("UPDATE papers SET given_at = now(), given_by = %s, how = %s, content = %s WHERE paper_id = %s", (user["sub"], body.how, Jsonb(content), paper_id))
    if p["kind"] == "insurer" and not p["corrects"]:
        _task(conn, p["patient_id"], p["encounter_id"], "clinical", f"Insurer's answer: {p['drug']}" + (f", {EYES[p['eye']]}" if p["eye"] in EYES else ""), p["eye"] if p["eye"] in EYES else None, "frontdesk",
              due=db.today(conn) + dt.timedelta(days=ANSWER_DAYS), detail="The facts have gone to the insurer. When the answer is there, write it under prior authorizations on the patient's page and close this with it.")
    return {"status": "given"}


# ---------- when something is corrected ----------

def _hold(conn, p, text: str) -> None:
    conn.execute("UPDATE tasks SET title = left(%(a)s::text || replace(title, %(a)s::text, ''), 300), detail = %(d)s WHERE task_id = %(t)s AND status = 'open'",
                 {"a": ASK, "t": p["task_id"], "d": f"The correction of the note says: \u201c{letters._words(text)[:400]}\u201d Ask the physician whether this paper should go, and what it should say."})


def _touches(p, text: str) -> bool:
    """May this correction of the note change that paper? Yes, unless every sentence is surely about something else (_calm) or about the eyes alone (the closed list of letters.py). An insurer's
    sheet quotes the correction itself, so there words about its own eye alone need no question; its drug, one for the same thing or another eye do."""
    for a, b in sorted((x for q in paper_words.read(text, paper_words.ANY_DAY) if not paper_words.same(p, q) for x in q["spans"]), reverse=True):
        text = text[:a] + " " + text[b:]                         # a request for another paper is not about this one
    sentences = [s for s in letters._sentences(text) if re.search(r"\w", s)]
    if any(letters._correction(s) == "hold" and not _calm(p, s) for s in sentences):
        return True
    if p["kind"] == "work":
        return False
    mine = cds.read(p["drug"]).ingredients
    mine |= next((m for _, m in PURPOSES if mine & m), frozenset())
    return any(not _calm(p, s) and (mine & cds.read(s).ingredients or p["eye"] in ("OD", "OS") and sr.sides(s) - {p["eye"]}) for s in sentences)


def note_corrected(conn, encounter_id, text: str) -> None:
    """The signed note was amended. A paper it may change waits for the physician; one that has gone gets a successor, and the physician is asked whether it is needed. Words that ask for a paper
    that is not there yet make one, and somebody asks."""
    conn.execute("SELECT 1 FROM papers WHERE encounter_id = %s ORDER BY paper_id FOR UPDATE", (encounter_id,))
    rows = conn.execute("SELECT p.*, t.status AS task_status FROM papers p JOIN tasks t USING (task_id) WHERE p.encounter_id = %s ORDER BY p.created_at, p.paper_id", (encounter_id,)).fetchall()
    rows = [p for p in rows if p["given_at"] or p["task_status"] == "open"]                      # one closed as not needed is no paper any more
    e = conn.execute("SELECT patient_id, date_of_service FROM encounters WHERE encounter_id = %s", (encounter_id,)).fetchone()
    for p in rows:
        if not _touches(p, text):
            continue
        if p["task_status"] == "open":
            _hold(conn, p, text)
        elif not any(q["corrects"] == p["paper_id"] for q in rows):                             # its own successor is looked at by itself
            what = "days" if p["kind"] == "work" else "eye"
            write(conn, e["patient_id"], encounter_id, {**p, "need": what, **({"eye": None} if what == "eye" else {})}, corrects=p["paper_id"],
                  ask=f"The first one has gone, and the correction of the note says: \u201c{letters._words(text)[:400]}\u201d Ask the physician whether a new one is needed, and for which {'days' if what == 'days' else 'eye'}. If not, close this as not done.", because=(now := compose(conn, p)) and _stale(p["content"], now))
    for a in read(text, e["date_of_service"]):
        if not any(paper_words.same(p, a) for p in rows):
            write(conn, e["patient_id"], encounter_id, {**a, "need": "days" if a["kind"] == "work" else None if a["eye"] else "eye", "said": letters._words(a["said"])},
                  ask=f"It was asked for in a correction of the note: \u201c{letters._words(a['said'])[:400]}\u201d Ask the physician " + ("for which days." if a["kind"] == "work" else "for which eye." if not a["eye"] else "whether it should go now."))


def _rows(c: dict) -> set[str]:
    """Every fact that stands on a sheet, without what only names or counts."""
    return {repr((e["eye"], k, sorted((a, b) for a, b in r.items() if a not in ("corrected", "last", "visits")))) for e in c["eyes"] for k in ("diagnoses", "measured", "treatments", "tried", "said", "reads") for r in e[k]} | \
        {repr((x["day"], x["text"])) for x in c["corrections"]}


def _who(c: dict) -> list:
    return [c["patient"], c.get("dob")]


def _stale(old: dict, new: dict, name_only=False) -> str | None:
    """What on the printed paper is not true any more, or was corrected since, as one mark (None: nothing). What came later is no reason."""
    gone = [f"{a} -> {b}" for a, b in zip(_who(old), _who(new), strict=True) if a != b]      # a second correction is another reason than the first
    if old["kind"] == "insurer" and not name_only:
        gone += sorted(_rows(old) - _rows(new)) + ([len(new["corrections"])] if len(new["corrections"]) > len(old["corrections"]) else [])
    return hashlib.sha256(repr(gone).encode()).hexdigest()[:16] if gone else None


def look(clinic, user, patient_id, name_only=False) -> None:
    """Something on the chart was corrected and is saved: is a paper that has gone still true (a note for work: the name on it)? Then a corrected one is written. In a transaction of its own, like summary.look (which calls it)."""
    try:
        with db.scoped(clinic, user) as conn:
            conn.execute("SELECT 1 FROM papers WHERE patient_id = %s AND given_at IS NOT NULL ORDER BY paper_id FOR UPDATE", (patient_id,))      # two corrections at one moment: the second one waits here, then looks
            rows = conn.execute("SELECT p.*, t.status AS task_status FROM papers p JOIN tasks t USING (task_id) WHERE p.patient_id = %s ORDER BY p.created_at, p.paper_id", (patient_id,)).fetchall()
            for p in rows:
                after = [q for q in rows if q["corrects"] == p["paper_id"]]
                if not p["given_at"] or p["kind"] == "work" and p["given_at"].date() < db.today(conn) - dt.timedelta(days=NAME_DAYS) or any(q["given_at"] or q["task_status"] == "open" for q in after):
                    continue                                     # not gone, long over, or its successor is looked at (it is written anew at every opening until it goes)
                now = compose(conn, p)
                if now and (mark := _stale(p["content"], now, name_only)) and mark not in {q["because"] for q in after}:      # closed as not needed for this very reason: not asked again
                    write(conn, patient_id, p["encounter_id"], {**p, "need": None}, corrects=p["paper_id"], because=mark)
    except Exception as exc:
        log.error("insurer's sheet not checked: %s", logsafe.error(exc))
