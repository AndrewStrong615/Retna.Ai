"""Told the assistant, and pressed: one sentence becomes finished rows of the note.

The visit assistant shows an instruction as one ready line ("Order an OCT macula right eye."). The press used to write that sentence into
the dictated text, where it was read again like any other sentence and often came back as a question about the very thing that had just
been pressed. Now the row is worked out here, from this ONE sentence, and the page shows it before the press: "Order: OCT macula, right
eye". The press files exactly that row as the physician's own entry.

Rules
- rows() is all or nothing and never guesses. Every part of the sentence must open in a known way, name a known thing and hold one eye at most, and EVERY other
  word must be a known harmless one (`_fine`): a time, or a reason made of the names of diseases. One unknown word gives None, and the sentence takes the
  old way (it is read like dictated words). Lists of words that must NOT be there were walked past in review ("whenever insurance approves", "she declined
  it", ", start Vigamox every hour"): to understand more, add words to `_REASON` or `_THING`, never relax that rule.
- A pressed sentence is read by the drug check like dictated words (`said`): "Refer to her PCP for asthma." counts when timolol is prescribed.
- What a pressed row says was seen by the physician, so the dictation is not asked for it again (`answered`): review_lists leaves out a
  line that equals a row of a pressed sentence. The server works that row out again from the sentence each time; an edited line is
  compared with the dictation like any other. The drug check, the allergy stop and the comparison with the chart never look at this.
- What contradicts the note is still said: an eye the assessment is not about (`other_eye`).
- Nothing is filed twice: `place` says for each row whether it is new, stands there already, or that something like it stands there with
  another eye, dose or time. Then nobody but the old way, which asks, may decide.
- A row filed from the doctor's own saved plan (own_plans.py) travels in the same list, as the row itself instead of a sentence (`own_row`). It is no dictated word: it stands in no
  text and is not read by the drug check, which sees the line it became.
"""
import functools
import json
import os
import re
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from . import cds, directions, med_list, order_details, order_eye, own_words, paper_words, plan_lines, returns, scribe
from . import said_findings as sf
from . import scribe_review as sr
from .diagnoses import CONCEPTS

I = re.I
MOST, LONG = 80, 500          # sentences of one visit, characters of one
Sentence = Annotated[str, StringConstraints(max_length=LONG)]

_PT = r"(?:(?:the |this )?patient|pt|her|him|them)"
_DESK = r"(?:the )?(?:front desk|front office|reception(?:ist)?|staff|office|desk|scheduler|billers?|assistant)"
_TECH = r"(?:the )?(?:technicians?|techs?|nurse)"
_STAFF = re.compile(rf"(?:please )?(?:(?:tell|ask|remind) (?P<a>{_DESK}|{_TECH}) (?:to |that |(?=(?:not to|about|she|he|they) ))|have (?P<b>{_DESK}|{_TECH}) |let (?P<c>{_DESK}|{_TECH}) know (?:that )?)(?P<what>\S.*)", I)
_IS_TECH = re.compile(_TECH, I)
_LETTER = re.compile(r"letter to (?!.*[,;:])\S.*", I)
_REFER = re.compile(rf"(?:refer(?: {_PT})?(?: back| out| urgently)*|(?:send|make|place|write) (?:an? |the )?(?:urgent )?referral|referral|send {_PT}(?: back)?(?: urgently)?) to (?P<to>\S.*)", I)
_CONSULT = re.compile(r"(?:get|order|obtain|request|arrange|schedule|book) (?:an? |the )?(?P<what>(?:[\w-]+ ){1,3}(?:consult(?:ation)?|evaluation|opinion|referral))\b(?P<rest>.*)", I)
_VISIT = re.compile(rf"(?:(?:see|bring|have|get|want|recheck) {_PT}(?: come| follow[ -]?up| return)?(?: back)?(?: here)?|(?:return|rtc|follow[ -]?up|recheck|come back)(?: visit)?(?: to (?:the )?clinic)?)\b(?P<rest>.*)", I)
_DAY = re.compile(rf"(?:bring|get|have|see|book|schedule) {_PT}(?: come)?(?: back)?(?: in)? (?:on |next |this )?(?:mon|tues|wednes|thurs|fri|satur)day(?: (?:morning|afternoon))?", I)
_ORDER = re.compile(rf"(?:please )?(?P<verb>order|get|obtain|do|run|perform|schedule|book|arrange|set up|set(?= {_PT} up for)|repeat)(?: {_PT})?(?: up)?(?: (?:for|with))?(?: (?:an?|the|another|one|some))* (?P<what>\S.*)", I)
_OFFICE = re.compile(r"(?:please )?(?:renew|get|obtain|request|submit|order|start) (?:(?:an?|the|her|his|their) )?(?:[\w-]+ ){0,3}?(?:prior )?(?:auth(?:ori[sz]ation)?|(?:outside |old )?records)\b(?: (?:for|from) (?:[\w.'-]+ ?){1,4})?", I)
_DRUG = re.compile(rf"(?:please )?(?:start(?: {_PT} on)?|begin(?: {_PT} on)?|prescribe(?: {_PT})?|add|put {_PT} on|give {_PT})\b (?P<what>\S.*)", I)
_DILATE = re.compile(rf"dilate {_PT}(?: now| today| again)?", I)

# tests and treatments that belong to an eye (the same list as web/lib/assistant/doing.ts)
_ONE_TEST = (r"(?:(?:[\w-]+ )?octs?(?: (?:of (?:the )?)?(?:macula|optic nerves?|nerves?|discs?|rnfl|retina|cornea|gcc|anterior segment))?|octa|(?:humphrey |goldmann |automated )?(?:\d\d-\d )?(?:visual )?fields?(?: tests?)?(?: \d\d-\d)?|hvfs?|"
             r"(?:fundus |disc |color |optic nerve |external )?photos?|autofluorescence|faf|b[ -]?scans?|topography|pachymetry|gonioscopy|biometry|(?:fluorescein |icg )?angiograms?|specular microscopy)")
_EYED = re.compile(r"\b(?:octs?|octa|(?:visual )?fields?|hvfs?|photos?|photographs?|autofluorescence|faf|b[ -]?scans?|a[ -]?scans?|ultrasounds?|ubm|topograph(?:y|ies)|tomography|pentacam|pachymetr(?:y|ies)|gonioscopy|biometr(?:y|ies)|iol ?master|"
                   r"specular microscopy|endothelial cell count|icg|angiogra(?:m|phy)s?|erg|schirmer(?:'s)?|surger(?:y|ies)|operation|phaco|lasers?|slt|yag|lpi|prp|iridotomy|capsulotomy|trabeculoplasty|trabeculectomy|vitrectomy|blepharoplasty|(?:ptosis|ectropion|entropion|lid|detachment) repair|"
                   r"injections?|(?:cataract|lens) extraction)\b", I)
_ELSEWHERE = re.compile(r"\b(?:ct|mr|cerebral|coronary|cardiac|carotid|temporal artery|neck|thyroid|renal|abdominal|chest)\W+(?:\w+ )?(?:angiogra\w+|ultrasounds?|scans?|photos?)|\b(?:angiogra\w+|ultrasounds?|scans?) of (?:the |her |his )?(?:head|neck|brain|carotid\w*|temporal arter\w+|chest|abdomen|thyroid|kidneys?)\b", I)
_IMAGING = re.compile(r"\boct|photo|\bfield|\bhvf|topograph|angiogra|scan\b|autofluor|\bfaf\b", I)
_CARED = re.compile(r"\b(?:surger(?:y|ies)|operation|phaco|lasers?|slt|yag|lpi|prp|iridotomy|capsulotomy|trabeculoplasty|trabeculectomy|vitrectomy|blepharoplasty|(?:ptosis|ectropion|entropion|lid|detachment) repair|injections?|(?:cataract|lens) extraction)\b", I)

# anything that makes it more or less than a plain instruction. Words for the staff are passed on as they were said, so there only a correction counts.
_FIX = re.compile(r"\b(?:sorry|actually|correction|scratch|never ?mind|cancel|i mean|i meant|wait|no,|make that|oops|rather)\b|\?", I)
_DOUBT = re.compile(r"\b(?:if|unless|until|only|not|don'?t|doesn'?t|won'?t|no|but|instead|except|or|either|whether|maybe|perhaps|possibly|consider|might|may|could|should|would|last|previous|prior|earlier|already|was|were|did|had|hold|stop|first|before|after|when|once(?! (?:a|per|daily|every|nightly|at)\b))\b", I)
_EYE = re.compile(r"\W*\b(?:(?:in|for|on|of|to|,)\s+)?(?:the |her |his )?(?:(?P<od>right eyes?|od)|(?P<os>left eyes?|os)|(?P<ou>both eyes|ou|bilateral(?:ly)?))\b", I)
_OPENING = re.compile(rf"(?:please )?(?:order|get|obtain|run|perform|do|schedule|book|arrange|set up|repeat|refer|send|see {_PT}|bring {_PT}|return|rtc|recheck|follow[ -]?up|start|begin|restart|prescribe|give {_PT}|put {_PT} on|letter to|write|tell|ask|have (?:{_PT}|{_DESK}|{_TECH})|let (?:{_DESK}|{_TECH})|"
                      r"dilate|refill|renew|continue|stop|discontinue|hold|increase|decrease|reduce|change|switch|taper)\b", I)

# ---------- known words ----------
_N = r"(?:\d{1,2}|an?|one|two|three|four|five|six|seven|eight|nine|ten|twelve|a couple(?: of)?|a few)"
_TIME = re.compile(rf"\b(?:(?:(?:in|within|for) )?(?:about )?{_N}(?: ?(?:to|or|-) ?{_N})?[ -](?:days?|weeks?|months?|years?|wks?|mos?)|today|tomorrow|tonight|now|this (?:week|month|morning|afternoon)|(?:at |on )?(?:the |his |her )?next visit|next (?:week|month|year))\b", I)
_SPECIALIST = "|".join(rx.pattern for what, _, names, _ in order_details.GROUPS if what == "specialist" for rx in names.values())
_SERVICE = re.compile(rf"(?:(?:the|an?|her|his|their|our) )?(?:(?:{_SPECIALIST}|neuro|optometr(?:y|ist)|nephrolog(?:y|ist)|pulmonolog(?:y|ist)|h(?:a)?ematolog(?:y|ist)|psychiatr(?:y|ist)|allerg(?:y|ist)|infectious disease|genetics?|vascular surgery|social work|physical therapy|sleep medicine|"
                      r"orbital surgery|ocularist|optician|anesthesia|second opinion|eye doctor|optometrist)(?: (?:specialist|service|clinic|surgeon|department|doctor))?|dr\.? [a-z][\w'-]+(?: (?:at|in|of) (?:the )?(?:" + _SPECIALIST + r")(?: (?:clinic|service))?)?)(?![\w-])", I)
_THING = re.compile(rf"(?:(?:cataract|glaucoma|retinal?|eyelid|lid|strabismus|corneal|eye) surgery|(?:ptosis|ectropion|entropion|lid|retinal detachment) repair|cataract extraction|corneal topography|{_ONE_TEST}|" + "|".join(f"(?:{rx.pattern})" for what, _, names, _ in order_details.GROUPS if what in ("laser or surgery", "test", "blood test or scan", "visual field") for rx in names.values())
                    + rf"|(?:(?:eylea|avastin|lucentis|vabysmo|beovu|ozurdex|aflibercept|bevacizumab|ranibizumab|faricimab|intravitreal|anti-vegf|eye) )?injections?|surgery|(?:yag )?laser|{plan_lines.TEST.pattern}|{_EYED.pattern})(?![\w-])", I)
_REASON = frozenset("""for of the a an her his with and to rule out ro r/o check checking evaluate evaluation evaluating follow monitor monitoring possible suspected suspicion new acute chronic mild moderate severe advanced early dry wet hole tear tears scar ulcer pain loss vision
    pressure nerve disc macula macular retina retinal cornea corneal lens iris angle angles lid lids narrow open closed progression progressing thinning bleeding fluid floaters flashes double headache headaches suspect worsening swelling swollen high low blurry blurred field defect
    growth lesion mass eye eyes orbit orbits brain head neck chest spine contrast baseline another repeat stat urgent urgently asap emergent routine dilated full formal color threshold central peripheral wide angle anterior posterior segment
    clinic service specialist surgeon consult consultation opinion here soon annual yearly without blood sugar 24-2 10-2 30-2""".split())
_VISIT_WORDS = _REASON | frozenset("visit appointment exam examination recheck repeat test photos photo oct octs iop dilation eylea avastin lucentis vabysmo injection injections refraction post op postop postoperative check-up checkup follow-up up gonioscopy pachymetry topography scan scans measurements vf hvf".split())
_SIG = frozenset("""once twice one two three four five six seven eight ten twelve half a an per times time x day days daily every other hour hours hourly week weeks month months at bedtime night nightly morning evening noon for then to and by mouth orally while awake as needed with food meals
    drop drops tablet tablets capsule capsules mg ml bid tid qid qhs qam qpm prn po gtt qd qod ribbon inch around the clock in""".split())


# these stand in names of the list as well, and say when, whether or for whom something is done
_NO_DISEASE = frozenset("""accompanied according acting affected affecting alternating associated based being classified coded combined completed defined delayed during family failed fitting following fully healing including increased decreased inhaled involving partially preceded
    primarily prolonged provided releasing requiring resolved resulting retained screening specified swimming testing treated triggered underdosing underlying unqualified unspecified""".split())


@functools.lru_cache(maxsize=1)
def _diseases() -> frozenset:
    """The words of the ICD-10 list that are no everyday words ("except", "should", "treatment" stand in it too)."""
    with open(os.path.join(os.path.dirname(__file__), "coding_data", "icd10cm-2026-eye.tsv"), encoding="utf-8") as f:
        text = " ".join(line.split("\t", 1)[1] for line in f)
    return frozenset(re.findall(r"[a-z]{4,}", text.lower())) - own_words._common() - _NO_DISEASE


def _fine(rest: str, known: frozenset = _REASON, times: int = 1) -> bool:
    """Is every word that stands beside the thing itself a known harmless one, with one time at most?"""
    if len(_TIME.findall(rest)) > times:
        return False
    return all(w in known or w in _diseases() for w in re.findall(r"[^\s,.;:()]+", _TIME.sub(" ", rest).lower()))


def _letters(text: str | None) -> list[dict]:
    from . import letters      # it has routes, so it needs main, which needs this
    return letters.read(text)[0]


def _eye(text: str) -> tuple[str, str] | None:
    """(the words without the eye, the eye or "NA"). None: two eyes, or a side named in another way."""
    named = {"OD" if m["od"] else "OS" if m["os"] else "OU" for m in _EYE.finditer(text)}
    if any(re.match(r"\s+(?!for\b|and\b|with\b|to\b)", text[m.end():]) and not _TIME.match(text[m.end():].lstrip()) and not re.match(r"\s+(?:stat|urgent(?:ly)?|asap)\b", text[m.end():], I) for m in _EYE.finditer(text)):
        return None      # "for left eye strabismus": without the eye the words say something else
    if re.search(r"\b(?:dr\.? [\w'-]+(?: [\w'-]+)?|optometrists?|doctors?),? o\.?d\b", text, I):
        return None      # an optometrist's title
    rest = _EYE.sub(" ", text)
    if len(named) > 1 or order_eye._EYEISH.search(order_eye._NO_SIDE.sub(" ", rest)):
        return None
    return " ".join(rest.split()).strip(" ,;"), next(iter(named), "NA")


def _title(t: str) -> str:
    t = re.sub(r"\s+([,.;])", r"\1", t).strip(" ,;.")
    return t[:1].upper() + t[1:]


_SOME_DRUG = re.compile(r"\b(?:(?<!dilating )drops?|steroids?|antibiotics?|ointments?|gels?|pills?|tablets?|dos(?:e|es|age)|double|halve|anesthetic|numbing)\b", I)      # a drug without its name


def _order(kind: str, title: str, eye: str) -> dict:
    o = scribe.Order(kind=kind, title=_title(title), eye=eye)
    return {"list": "orders", **o.model_dump()}


def _runs_on(what: str) -> bool:
    """"Letter to Dr. Kim start timolol ...", "call him order an OCT ...": a second instruction said without a stop. "Call her to schedule the surgery" is one."""
    return any(_OPENING.match(what[x.end():]) and not re.search(r"\b(?:to|the|an?|his|her|their|about|for|of|on|prior|in|from|with)$", what[:x.start()], I) for x in re.finditer(r"\s+", what))


def _one(p: str) -> list[dict] | None:
    """The rows of one part of the sentence."""
    if m := _STAFF.fullmatch(p):
        tech = _IS_TECH.fullmatch(m["a"] or m["b"] or m["c"])
        eyes = sr.sides(re.sub(r"\b(?:right|left|both) (?:ears?|arms?|hands?|legs?|knees?|hips?|sides?)\b", " ", p, flags=I))
        # a drug needs the drug check, a visit is booked from the note, and a second instruction is not the staff's: none of these may hide in a message
        if _runs_on(m["what"]) or own_words.drugs_said(p) or own_words._drugs(p) or _SOME_DRUG.search(p) or len(eyes) == 2 and re.search(r"\bnot\b", p, I) or returns.return_days(m["what"], None) or any(_OPENING.match(m["what"][x.end():]) for x in re.finditer(r"[,;.]\s*(?:and |then )*|\s(?:and|then) ", m["what"])):
            return None
        return [_order("test" if tech else "referral", p, "OU" if len(eyes) == 2 else next(iter(eyes), "NA"))]
    if _DOUBT.search(p):
        return None
    if _LETTER.fullmatch(p):
        if _runs_on(p[len("letter to "):]):
            return None
        wants = _letters(p + ".")
        return [{"list": "plan", "text": _title(p) + "."}] if len(wants) == 1 and not wants[0]["off"] and wants[0]["key"] not in ("letter", "other letter") else None
    if _DILATE.fullmatch(p):
        return [_order("test", p, "NA")]
    if _DAY.fullmatch(p):              # signing cannot book a weekday, so somebody has to
        return [_order("referral", f"Book the visit: {p[0].lower()}{p[1:]}", "NA")]
    if _OFFICE.fullmatch(p):
        return [_order("referral", p, "NA")] if plan_lines.errand(p) else None
    if m := _DRUG.fullmatch(p):
        return _drug(m["what"])
    if m := _VISIT.fullmatch(p):
        with_them = re.search(rf"\b(?:with|to|at|by|in) (?:{_SERVICE.pattern})", m["rest"], I)      # their visit, not ours
        good = _TIME.search(m["rest"]) and not re.match(r"\s+(?:the|an?|his|her)\b", m["rest"] if not re.match(r"recheck", p, I) else "") and _fine(m["rest"], _VISIT_WORDS) and not with_them and not sr.SIDE.search(p)
        return [{"list": "follow_up", "text": _title(p)}] if good and len(returns.return_days(p, None)) == 1 else None
    if not (split := _eye(p)):
        return None
    bare, eye = split
    if m := _REFER.fullmatch(bare):
        to = _SERVICE.match(m["to"])
        return [_order("referral", bare, eye)] if to and _fine(m["to"][to.end():]) else None
    if m := _CONSULT.fullmatch(bare):
        to = _SERVICE.match(m["what"])
        return [_order("referral", bare, eye)] if to and _fine(m["what"][to.end():] + m["rest"], _REASON | {"referral"}) else None
    if not (m := _ORDER.fullmatch(bare)):
        return None
    what, again = m["what"], "Repeat " if m["verb"].lower() == "repeat" else ""
    lead = re.match(r"(?:(?:repeat|baseline|urgent|stat|dilated|formal|full|routine|new) )*", what, I)
    if not (thing := _THING.match(what, lead.end())) or not _fine(what[:lead.end()] + _THING.sub(" ", what[lead.end():])):
        return None
    if re.search(rf"[,;] *(?:and )?(?:an? |the )?(?:mri|mra|mrv|cta?|x-?ray|ultrasound|{_ONE_TEST})\b", what[thing.end():], I) and re.search(r"\b(?:for|to|rule)\b", what, I):      # a second scan behind the reason for the first
        return None
    first = thing[0]
    needs = bool(_EYED.search(_ELSEWHERE.sub(" ", what)))
    if needs and eye == "NA":
        return None
    if (two := re.fullmatch(rf"({_ONE_TEST}) and (?:an? |the )?({_ONE_TEST})\b(.*)", what, I)) and not _EYED.search(two[3]):         # two tests are two orders: each is done and ticked off by itself
        return [_order("imaging" if _IMAGING.search(t) else "test", again + (t if again else _title(t)) + two[3], eye) for t in two.group(1, 2)]
    if len(_EYED.findall(what)) > 1 and re.search(r",|\band\b|\bplus\b|\bwith\b", what, I) and needs:
        return None
    named = {what for what, _, names, _ in order_details.GROUPS if order_details._names(names, first)}
    kind = "procedure" if _CARED.search(first) or "laser or surgery" in named else "imaging" if _IMAGING.search(first) or "visual field" in named else "test" if _EYED.search(first) else plan_lines._kind(first)[0]
    return [_order(kind, again + what, eye)]


_OFTEN = re.compile(r"\b(?:(?:once|twice|(?:one|two|three|four|five|six|eight|\d+) times|\d+x) (?:a |per |each |every )?da(?:y|ily)|(?:once|twice) (?:a|per|every) (?:week|month)|daily|every (?:other )?(?:(?:\w+ )?hours?|day|night|morning|evening|week)|q ?\d+ ?h(?:ours?|rs?)?|hourly|nightly|bid|tid|qid|qhs|qam|qpm|qd|qod|"
                    r"(?:at |every )?(?:bedtime|night)|(?:in the )?(?:morning|evening)|at noon|as needed|prn|around the clock)\b", I)


def _clear(sig: str) -> bool:
    """Do the directions say how often, and only one thing? "Twice a day four times a day", "at night twice a day", "3 to 4 times a day" do not; "every morning and at bedtime", "... then once a day", "once a day at bedtime" do."""
    found = list(_OFTEN.finditer(sig))
    if not found or re.search(r"\d ?(?:to|or|-) ?\d|\b(?:one|two|three|four|five|six) (?:to|or) (?:two|three|four|five|six|eight)\b", sig, I):
        return False
    return all(re.search(r"\b(?:and|then)\b", sig[a.end():b.start()], I) or re.fullmatch(r"(?:once|one time|1x).*|daily|qd", a[0], I) and re.search(r"bedtime|night|morning|evening|noon", b[0], I) or b[0].lower() in ("as needed", "prn", "around the clock")
               for a, b in zip(found, found[1:]))


_DROPPED = {"in", "on", "to", "the", "of", "a", "an", "drop", "drops", "eye", "eyes", "her", "his", "ophthalmic", "solution", "start"}


def _drug(what: str) -> list[dict] | None:
    if len({n for *_, n in own_words._drugs(what)}) != 1:
        return None
    n = own_words._drugs(what)[0][2]
    sent = f"Start {what}."
    line = own_words.prescription(n, sent, sent)
    if not line or (line["eye"] == "NA") != bool(own_words._oral(line["words"])) or not _clear(line["sig"]):      # a tablet has no eye ("100 mg od" is once a day), a drop has one
        return None
    m = scribe.MedDraft(name=line["name"], eye=line["eye"], sig=line["sig"])
    said, sig = (re.findall(r"q\d+h|[a-z]+|\d[\d./%]*", t.lower()) for t in (_EYE.sub(" ", what), m.sig))
    left = [w for w in said if w not in sig and w not in m.name.lower() and w not in _DROPPED]
    # "twice a day the day of surgery", "four times a day both lids", "then recheck": directions that lost a word, or hold one that is none
    if left or not sig or re.match(r"\d*\.\d", m.sig) or any(w not in _SIG and not re.match(r"\d|q\d+h$", w) for w in sig) or re.search(r"\bthe\b(?! (?:morning|evening|clock)\b)", m.sig, I):
        return None
    return [{"list": "medications", **m.model_dump()}]


def _parts(words: str) -> list[str]:
    """"Order an OCT, right eye. Return in 4 weeks.", "order an OCT right eye and see her in 4 weeks": one instruction each. Words that open nothing stay with what stands before them."""
    out: list[str] = []
    for s in re.split(r"(?<=[.!;])(?<!\b[DM]r\.)(?<!\bMrs\.)(?<!\bMs\.)(?<!\bSt\.)\s+", words):
        at = 0
        if not _STAFF.fullmatch(s.strip(" .")):              # what the staff is told goes to them whole
            for m in re.finditer(r"(?:,\s*|\s+)(?:and then |and |then |also )|,\s*", s, I):
                if _OPENING.match(s[m.end():]) and not re.search(r"\b(?:for|to|with|about)\W*$", s[at:m.start()], I):
                    out.append(s[at:m.start()])
                    at = m.end()
        out.append(s[at:])
    return [t for t in (" ".join(p.split()).strip(" .,;") for p in out) if t]


def rows(words: str) -> list[dict] | None:
    """The rows one pressed sentence stands for, or None = not sure, so it is read like any dictated sentence."""
    words = " ".join((words or "").split())
    if not words or len(words) > LONG or _FIX.search(words):
        return None
    if len(paper_words.read(words, paper_words.ANY_DAY)) == 1 and paper_words.only_a_paper(words):      # signing writes it from this sentence (papers.py)
        return [{"list": "plan", "text": _title(words) + "."}]
    out: list[dict] = []
    for p in _parts(words):
        got = _one(p)
        if not got:
            return None
        out += got
    if len(out) != len({repr(r) for r in out}) or sum(r["list"] == "follow_up" for r in out) > 1 or len(out) > 6:
        return None
    return out or None


# ---------- the review ----------
@functools.lru_cache(maxsize=512)
def _own(s: str) -> tuple[str, dict] | None:
    if not s.startswith('{"own_plan":'):
        return None
    try:
        r = json.loads(s)
        mark, what = str(r.pop("own_plan")), r.pop("list")
        if what in ("follow_up", "plan"):
            return (mark, {"list": what, "text": r["text"]}) if set(r) == {"text"} and isinstance(r["text"], str) and r["text"].strip() else None
        line = {"orders": scribe.Order, "medications": scribe.MedDraft}[what](**r)
        if getattr(line, "kind", "") == "procedure" or getattr(line, "refill", False):      # never in a plan
            return None
        return mark, {"list": what, **line.model_dump()}
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def own_row(s: str) -> dict | None:
    """The row of the doctor's own saved plan that this entry stands for (own_plans.token), or None: it is a pressed sentence."""
    got = _own(s)
    return dict(got[1]) if got else None


def _key(r: dict) -> tuple:
    return (r["list"], *(tuple(sr.words(str(v))) if k in ("title", "name", "sig", "text") else v for k, v in sorted(r.items()) if k != "list"))


def answered(told: list[str] | None) -> set[tuple]:
    """The rows of the sentences that were pressed, as keys for `is_told`."""
    return {_key(r) for s in (told or [])[:MOST] for r in _rows(s)}


def is_told(keys: set, what: str, line) -> bool:
    """Is this line of the submitted note exactly a pressed row?"""
    if not keys or line is None:
        return False
    return _key({"list": what, **({"text": line} if isinstance(line, str) else line.model_dump())}) in keys


def same_row(r: dict, line) -> bool:
    return is_told({_key(r)}, r["list"], line)


def other_eye(keys: set, orders, medications, assessment: str | None) -> list[dict]:
    """A pressed row for one eye, while the assessment is surely about the other one only."""
    about = sr.sides(assessment or "")
    if len(about) != 1 or sr.CORRECTION.search(assessment or ""):
        return []
    side, out, taken = next(iter(about)), [], {}
    word = {"OD": "right", "OS": "left"}
    for what, lines, name in (("orders", orders, lambda o: o.title), ("medications", medications, lambda m: m.name)):
        for x in lines:
            if x.eye in ("OD", "OS") and x.eye != side and is_told(keys, what, x):
                out.append({"kind": "laterality", "field": f"{what}[{sr.item_key(name(x), taken)}]", "code": "eye_mismatch",
                            "message": f"{name(x)}: {word[x.eye]} eye, and the assessment is about the {word[side]} eye",
                            "bound": {"told": name(x), "eye": x.eye, "assessment": side}})
    return out


# ---------- words said behind it ----------
def against(found: list[dict], after: str | None, calm=None) -> str | None:
    """Do the words dictated behind a pressed sentence perhaps change it? "Sorry, left eye.", "Left eye.", "No, skip the OCT.", the same drug or test once more.
    Then the sentence stays in the text and is read together with them. When unsure: yes, which costs a question.
    A change is said right behind it, or it names what it changes. So right behind it only surely harmless sentences count; once a topic of its own was begun ("Here for her
    injection.", "Cornea clear both eyes.", "Assessment: ..."), a sentence with a subject of its own (a complaint, a disease, a part of the eye, a drug) that does not speak of the pressed
    thing is another matter, and one without ("She does not want to go.", "Both eyes.") still opens it.
    Gives the first sentence that may change it. `calm` (papers.py): True = that sentence is surely about something else, False = it speaks of this very thing, None = not known."""
    another = False
    for a, b in sr.sentences(after or ""):
        s = after[a:b]
        if calm and (known := calm(s)) is not None:
            if not known:
                return s
            another = True
            continue
        topic = _topic(s, found)
        if (_BINDS if another else _BINDS_NEXT).search(s) and not rows(s) or _clash(s, found):
            return s
        if not (_harmless(s, found) or (topic or another and _subject(s, found)) and not _speaks(s, found)):
            return s
        another = another or topic
    return None


# A condition, a doubt, a preference: said right behind a pressed sentence it belongs to it, whatever else it names ("If vision drops.", "Dry eye first.", "Not until the sugars are better.").
_BINDS = re.compile(r"^\W*(?:(?:and|but|so) )*(?:if|unless|until|once(?! (?:a|per|daily|every)\b)|when(?:ever)?|after|before|provided|assuming|as soon as|in case|get|first|not|sooner|earlier)\b|^\W*[\w ]{1,20} first\b|\bfirst\W*$|\bunless\b|\b(?:should|could|would|may ?be|perhaps|consider)\b(?! normally)|\bprefers?\b|\bhappy\b|\bready\b|\bextend\b|\bso (?:we|i)\b|"
                    r"\b(?:i|we)(?:'ll| will| can)(?: just)? (?:follow|watch|treat|wait|hold|keep|manage|do)\b|\b(?:follow|treat|watch|manage) (?:him|her|them|it)(?: here)?\W*$|, not (?:the )?[\w ]{2,20}\W*$|, that is\W*$|\bwe can (?:pause|skip|stop|extend|wait|leave)|\b(?:is|are) (?:enough|gone)\W*$|"
                    r"\b(?:stopped|allergic to|take|took|tried|try|use|used|had|get|got|do|does|did|tolerate|afford) (?:it|that|this|them|those)\b|\ballergic\W*$|\b(?:beta|carbonic|prostaglandin|calcium|alpha)[ -](?:blockers?|anhydrase|analogs?|agonists?)\b", I)
_BINDS_NEXT = re.compile(_BINDS.pattern + r"|\b(?:if|until|when|whenever|before|enough|wait\w*|watch\w*|stopped|allerg\w*|because|due to|weeks? (?:is|are)|(?:ten|\w+) weeks?\W*$)\b", I)
_ASIDE = re.compile(r"\W*(?:(?:all |her |his |the )*questions (?:were |have been )?answered|(?:no known (?:drug )?allergies|nkda)|(?:past )?(?:ocular|medical|family|social) history (?:of|is|was|includes|notable)\b[^,;]*|(?:we )?(?:discussed|reviewed) (?:the )?risks and benefits|(?:she|he|patient) (?:understands|agrees|expressed understanding))\W*", I)
_HEADING = re.compile(r"^\W*(?:assessment|impression|diagnos[ie]s|plan|exam(?:ination)?|slit lamp(?: exam)?|dilated exam|fundus(?: exam)?|a/p|a|p)\s*:\s*", I)
_MEASURED = re.compile(r"(?!.*%)(?=.*(?:\d|\b(?:cf|hm|lp|nlp)\b))\W*(?:(?:the|right|left|both|eyes?|od|os|ou|pressures?|iop|va|visual acuity|vision|acuity|is|was|are|and|by|applanation|tono-?pen|goldmann|icare|at|with|without|correction|glasses|sc|cc|ph|pinhole|no improvement|mm ?hg|cf|hm|lp|nlp|[\d/:.+-]+)\b\W*)+", I)
_KEEPS = re.compile(rf"(?:please )?(?:continue|keep(?: {_PT})? on|stay on)\b (?P<what>\S.*)", I)
_OF_DISEASE = _REASON | frozenset("stable controlled uncontrolled well poorly stage type visually significant age-related primary secondary nuclear sclerosis cortical syndrome disease nonproliferative non-proliferative proliferative diabetic both right left od os ou bilateral bilaterally in is are".split())


def _harmless(sentence: str, found: list[dict]) -> bool:
    """Is this sentence, dictated behind a pressed one, surely about something else? Only known whole kinds of sentences are: a plain finding, a measurement, the name of a
    disease, a drug that goes on, another instruction. A list of ways to take something back is never complete ("On second thought, no.", "She declined the drop.", "Once a day.")."""
    t = re.sub(r"^(?:(?:the )?patient|she|he) has ", "", _HEADING.sub("", " ".join(sentence.split())), flags=I)
    if not re.search(r"\w", t) or _MEASURED.fullmatch(t) or _ASIDE.fullmatch(t):
        return True
    if _FIX.search(t):
        return False
    if m := _KEEPS.fullmatch(t.strip(" .")):
        more = _drug(m["what"])
        return bool(more) and not any(x["list"] == "medications" and _related(x["name"], more[0]["name"]) for x in found)
    if more := rows(t):
        return all(w == "new" for w in place(more, medications=[_Line(x) for x in found if x["list"] == "medications"], orders=[_Line(x) for x in found if x["list"] == "orders"],
                                             follow_up=next((x["text"] for x in found if x["list"] == "follow_up"), None), plan=next((x["text"] for x in found if x["list"] == "plan"), None)))
    eyes = {x["eye"] for x in found if x.get("eye") in ("OD", "OS")}
    if len(eyes) == 1 and sr.sides(t) - eyes and not sr.sides(t) & eyes:      # only the other eye is named
        return False
    if (seen := sf.read(t)) and all(f.sure for f in seen):      # "Macula flat both eyes."; an exam of the lens beside its operation is no other matter
        return not (re.search(r"\blens\b|cataract|pciol|pseudophak", t, I) and any(x["list"] == "orders" and x["kind"] == "procedure" for x in found))
    return any(c[1].search(t) for c in CONCEPTS) and not _TIME.search(t) and _fine(t, _OF_DISEASE)


_SYMPTOM = (r"pain(?:ful|less)?|itch\w*|burning|gritt\w*|redness|tearing|discharge|floaters?|flash(?:es)?|curtain|blurr\w*|distort\w*|glare|halos|double vision|light sensitiv\w*|headaches?|vision|trauma|diabet\w*|glaucoma|"
            r"degeneration|hypertension|allergic|complaints?|symptoms?|bump|swelling|swollen")
_OPENS = re.compile(rf"^\W*(?:okay,? |so,? )*(?:(?:she|he|(?:the |this )?patient)(?: is|'s)? )?(?:an? )?(?:here (?:today )?(?:for|because|with)|(?:annual|yearly|routine|comprehensive|diabetic|complete)\b.*\bexam|complains of|presents with|new patient|referred by|woke up|"
                    rf"{_N}[ -]years?[ -]old|type [12] diabetes)\b|\b(?:follow(?:ing)?[ -]?up (?:for|of|visit)|post[ -]?op(?:erative)? (?:day|week|month)|follow[ -]?up(?:\W*$|,)|{_N} (?:days?|weeks?|months?|years?) (?:after|status post|ago|out|on|since))\b|"
                    r"^\W*(?:assessment|impression|diagnos[ie]s|plan|exam(?:ination)?|slit lamp(?: exam)?|dilated exam|fundus(?: exam)?)\s*:\s*\w|"
                    rf"\b(?:{_SYMPTOM})\b", I)
_POINTS = re.compile(r"\b(?:it|that|this|these|those|(?:this|that|the \w+) one|one more|same|too|also|as well|only|just|no need|without|both(?! eyes)|all)\b", I)      # words of a correction: then it is no topic of its own
_CLINICAL = re.compile(r"\b(?:lids?|lash(?:es)?|conjunctiva\w*|sclera\w*|cornea\w*|chamber|iris|pupils?|lens|vitreous|macula\w*|retina\w*|disc|nerves?|vessels?|periphery|angles?|gonioscopy|cup|cell|flare|cataracts?|drusen|edema|fluid|hemorrhages?|tears?|"
                       r"breaks?|holes?|detachment|traction|staining|infiltrate|hypopyon|precipitates|synechiae|pigment|microaneurysms|exudates|neovascular\w*|membrane|iol|pressures?|iop|acuity|motility|extraocular|risks|warnings|precautions|"
                       r"a1c|blood (?:sugar|pressure)|sugars?|asthma|medications?|drops?|injections?|surgery|laser|amsler|compresses|scrubs|vitamins|tears|glasses|lesion|chalazion|stye|allerg(?:y|ies)|performed|injected|implant|retinopathy|return(?:s| in| for| as| tomorrow)|warm|breakup|schirmer|oct|octs|fields?|photos|biometry)\b", I)
_TAKEN_BACK = re.compile(r"\b(?:instead|declin\w*|refus\w*|skip\w*|hold (?:off|that|it|on)|let'?s (?:hold|not|wait)|cancel\w*|forget|undo|second thoughts?|not (?:needed|necessary|today|yet|now)|(?:the )?other (?:eye|one|side)|wrong|change (?:that|it|my)|"
                         r"delete|erase|remove that|strike|leave (?:that|it) out|don'?t (?:do|order|start|send|give|book|schedule|call)|do not (?:do|order|start|send|give|book|schedule|call)|postpone\w*|defer\w*|on hold|both of (?:them|those|these)|all of (?:that|those|this)|orders?|ordered|wanted|wants?(?! to proceed)|assistant|disregard|ignore|mistake|make it|(?:do|does|did)(?:n'?t| not) (?:want|need|have to)|no need|treat|(?:eye|one|side|left|right|him|her|it|that|field|oct) too|too\W*$|as well|(?<!about the )same|ditto|likewise|bad idea|better (?:option|choice|idea|served|off)|too (?:shallow|dense|cloudy|hazy|risky|frail|sick|young|old|early|soon|late|far|long)|too (?:high|low|much) to|leave (?:her|him) (?:on|off|alone)|nothing (?:until|for now)|so (?:today|tomorrow|tonight|both|one|two|three|four|five|six|eight)|"
                         r"what (?:i|we) (?:really )?(?:need|want)|makes? (?:it impossible|more sense)|without it|need it|impossible|tonight|let me get|scanned|imaged|already|(?:was|is|been|got) done|done (?:last|before|elsewhere|at))\b", I)
_OPERATIONS = "SLT YAG LPI PRP cataract surgery injection"
_SOON = re.compile(r"\bbe seen\b|\b(?:to see|go|goes|get (?:her|him|them) in|needs? (?:it|to))\b.*\b(?:today|tonight|tomorrow|this week)\b|\b(?:asap|urgent\w*|emergen\w+|right away)\b", I)
_WARNED = re.compile(r"\b(?:call|if|warnings?|precautions?|go to the (?:er|emergency))\b", I)      # "Call right away with new floaters.": advice to the patient
_KIND_WORDS = {"imaging": r"scans?|tests?|testing|imaging|pictures?|photos?", "test": r"scans?|tests?|testing|labs?|blood ?work|dilat\w*", "procedure": r"surger\w*|lasers?|inject\w*|operat\w*|procedures?|treat\w*|observ\w*|biometry|pre-?op|glasses",
               "referral": r"referrals?|refer(?:red)?|specialists?|dr|doctors?|appointments?|calls?(?! right away| if| us| for)|phone|daughter|son|wife|husband|family", "medications": r"drops?|medic\w+|meds?|ointments?|gels?|prescri\w+|tablets?|pills?|antibiotics?|steroids?|prostaglandins?|beta[ -]?blockers?|treat\w*|observ\w*|bottles?|gtts?",
               "follow_up": r"returns?|rtc|daily|weekly|every day|prn|as needed|hours|(?:that|the same) visit|(?:pressure )?checks?|get (?:him|her|them) in|discharged?|(?:come|bring|back) .*|see (?:him|her|them)|next visit|follow[ -]?up(?! for| of| visit)|recheck|(?:in|for) (?:\w+ ){1,3}(?:days?|weeks?|months?|years?)|tomorrow|next (?:week|month|year)|monday|tuesday|wednesday|thursday|friday", "family": r"calls?(?! right away| if| us)|phone|tell|daughter|son|wife|husband|family|privacy|front desk|technician", "plan": r"letters?|writ(?:e|ten)|pcp|primary (?:care|doctor)|send|sent|dr|doctors?"}


_TELLS = re.compile(r"\b(?:was|were|is|are|does|did|will|gone|went|please|everything|every (?:time|one)|enough|fine|good|better|stable|clinic|doctor|specialist|service|follows|out of|ruled|checked|can|own|one|ones|we|i|you|for (?:her|him))\b", I)      # "Burning was terrible.", "Glaucoma please.": a remark, no complaint
_COMPLAINS = re.compile(r"^\W*(?:((?:she|he|(?:the |this )?patient)) (?:has|is having|reports|notes|noticed|complains of|describes|denies|feels)\b.*|"
                        r"(?:(?:no|some|mild|moderate|severe|new|red|sudden|occasional|worsening|both|left|right|irritated|dry|sore|swollen|crusty|watery|branch|central|primary|open|angle|ocular|contact|metal|bump|and) )*(?:trauma|pain\w*|itch\w*|crusty|burning|gritt\w*|red\w*|tearing|discharge|floaters?|"
                        r"flash(?:es)?|curtain|blurr\w*|distort\w*|glare|halos|double vision|light sensitiv\w*|headaches?|diabet\w*|glaucoma|macular|hypertension|keratoconus|occlusion|complaints?|symptoms?|bump|swelling|metal)\b)", I)


_INJECTED = re.compile(r"\b(eylea|avastin|lucentis|vabysmo|beovu|syfovre|izervay|ozurdex|iluvien|triesence|aflibercept|bevacizumab|ranibizumab|faricimab)\b", I)


def _clash(sentence: str, found: list[dict]) -> bool:
    """Another service named by itself behind a referral ("Cornea too.", "Glaucoma."), narrow angles beside "dilate him", metal beside an MRI, a lens implant in the eye whose cataract
    is to be taken out, the disease "on the right" beside a left eye."""
    sides = sr.sides(sentence)
    if re.search(r"\b(?:is|are) (?:on|in) (?:the|her|his) (?:right|left)\b", sentence, I) and any(x.get("eye") in ("OD", "OS") and sides and x["eye"] not in sides for x in found):
        return True
    return any(x["list"] == "orders" and (x["kind"] == "referral" and re.fullmatch(rf"\W*(?:and |to |or |also )*{_SERVICE.pattern}(?: too| also| please| instead)?\W*", sentence, I)
                                          or _DROPS_IN.search(x["title"]) and re.search(r"(?<!open )(?<!open-)\bangles?\b(?!.*\bopen\b)|angle.closure|\bshallow\b", sentence, I)
                                          or re.search(r"\bmr[iav]\b", x["title"], I) and re.search(r"\bmetal\w*|pacemaker|defibrillator|cochlear|shrapnel|claustro\w+", sentence, I)
                                          or re.search(r"\bcataract|\bphaco", x["title"], I) and re.search(r"pseudophak\w*|\bpc ?iol|\baphak\w*", sentence, I) and (not sides or x["eye"] in sides)
                                          or (mine := _INJECTED.findall(x["title"])) and any(d.lower() not in {m.lower() for m in mine} for d in _INJECTED.findall(sentence))) for x in found)


def _topic(sentence: str, found: list[dict]) -> bool:
    """Does this sentence surely begin something else: why the patient is here, a finding of the exam, the assessment?"""
    eyes = {x["eye"] for x in found if x.get("eye") in ("OD", "OS")}
    if len(eyes) == 1 and sr.sides(sentence) - eyes and not sr.sides(sentence) & eyes:
        return False
    return bool(m := _OPENS.search(sentence)) and (":" in sentence or not _POINTS.search(sentence)) and (not re.fullmatch(_SYMPTOM, m[0], I) or bool(c := _COMPLAINS.match(sentence)) and (bool(c[1]) or not _TELLS.search(sentence))) or bool(_MEASURED.fullmatch(sentence) and re.search(r"pressure|iop|vision|va\b|acuity", sentence, I)) or bool((seen := sf.read(sentence)) and all(f.sure for f in seen) and _harmless(sentence, found))


def _subject(sentence: str, found: list[dict]) -> bool:
    """Has it a subject of its own: a complaint, a disease, a part of the eye, a treatment that was given, a return visit, a drug (unless a drug was pressed)?"""
    return bool(_OPENS.search(sentence) or _CLINICAL.search(sentence)) or any(c[1].search(sentence) for c in CONCEPTS) or not any(x["list"] == "medications" for x in found) and bool(own_words.drugs_said(sentence))


def _speaks(sentence: str, found: list[dict], before: bool = False) -> bool:
    """Does this sentence speak of a pressed thing, by its name or its kind, or does it take something back? Said `before` it, bare directions are another drug's, and an operation that
    is named is that one."""
    t = " ".join(sentence.split())
    if _FIX.search(t) or _TAKEN_BACK.search(t) or _SOON.search(t) and not _WARNED.search(t):
        return True
    said = set(sr.content(t))
    named = [t[a:b] for a, b, *_ in own_words.drugs_said(t)]
    other = _things(t) & _things(_OPERATIONS)
    for x in found:
        kind = "family" if x["list"] == "orders" and plan_lines.errand(x["title"]) else x["kind"] if x["list"] == "orders" else x["list"]
        if before and kind == "procedure" and other and not other & _things(x["title"]):
            continue
        if re.search(rf"\b(?:{_KIND_WORDS[kind]})\b", t, I) and not (x["list"] == "medications" and named and not any(_related(n, x["name"]) for n in named)):
            return True
        if x["list"] == "orders" and (_things(x["title"]) - {"macula", "optic nerve"}) & (_things(t) | said):
            return True
        if x["list"] == "medications" and (any(_related(n, x["name"]) for n in named) or not named and not before and re.search(r"%|\b(?:mg|daily|bid|tid|qid|qhs|hourly|bedtime|times? a day|once|twice|(?:every|each) (?:day|hour|night|morning)|for (?:\w+ ){1,3}(?:days?|weeks?|months?))\b", t, I)):
            return True
    return False


class _Line:
    """A row with the names of a stored line."""
    def __init__(self, r: dict):
        self.__dict__.update(r)


# ---------- where it goes ----------
def _things(title: str) -> set[str]:
    """What an order is about: named tests, treatments and services, else its own words."""
    found = {(what, n) for what, ctx, names, _ in order_details.GROUPS if not ctx or ctx.search(title) for n in order_details._names(names, title)}
    named = {n for what, n in found if what in ("test", "laser or surgery", "drug", "specialist", "blood test or scan")}
    return named or set(sr.content(title)) - {"order", "repeat", "schedule", "obtain", "get", "refer", "week", "weeks", "month", "months"}


def _related(a: str, b: str) -> bool:
    """One drug under two names, or one that holds the other (Cosopt, timolol)."""
    return directions.same_drug(a, b) or bool(med_list.drugs(a) & med_list.drugs(b)) or bool(cds.read(a).ingredients & cds.read(b).ingredients)


def _eyes(e: str) -> set[str]:
    return {"OD", "OS"} if e in ("OU", "NA") else {e}


_BOOK, _DROPS_IN = re.compile(r"Book the visit\b", I), re.compile(r"\bdilat", I)
_ERRAND = frozenset("call phone ring tell ask remind let know get give send contact message front desk office staff reception receptionist technician tech nurse have request obtain renew his her him them their she that patient please repeat recheck again check measure eye eyes both right left back".split())


def _about(title: str) -> set[str]:
    """What a word to the staff is about: "the pressures" is "the pressure"."""
    return {w.removesuffix("s") for w in set(sr.content(title)) - _ERRAND}


def _books(title: str) -> bool:
    """Is this order for the staff the return visit itself?"""
    return bool(_BOOK.match(title) or plan_lines.errand(title) and re.search(rf"\b(?:book|schedule|see|bring) {_PT}\b|\b(?:return|follow[ -]?up) (?:visit|appointment)\b", title, I))


def _alike(o, r: dict) -> bool:
    """Perhaps the same order in other words: two operations or lasers, two referrals of which one names no known service ("a neuro consult"), two booked visits."""
    a, b = o.title, r["title"]
    if _things(a) & _things(b) or _BOOK.match(a) and _BOOK.match(b) or _CARED.search(a) and _CARED.search(b) or _DROPS_IN.search(a) and _DROPS_IN.search(b):
        return True
    if o.kind == r["kind"] == "referral" and not plan_lines.errand(a) and not plan_lines.errand(b):
        known = [{n for what, ctx, names, _ in order_details.GROUPS if what == "specialist" for n in order_details._names(names, t)} for t in (a, b)]
        return not all(known) or bool(known[0] & known[1])
    return False


def _placed(r: dict, *, medications, orders, follow_up: str | None, plan: str | None) -> str:
    if r["list"] == "orders":
        same = [o for o in orders if _alike(o, r) and _eyes(o.eye) & _eyes(r["eye"])]
        if any(sr.words(o.title) == sr.words(r["title"]) and o.eye == r["eye"] for o in same):
            return "there"
        if plan_lines.errand(r["title"]):              # "Call his son" beside "call his daughter" are two; "Phone the daughter" is the same one
            want = _about(r["title"])
            same = [o for o in orders if _BOOK.match(o.title) and _BOOK.match(r["title"]) or _DROPS_IN.search(o.title) and _DROPS_IN.search(r["title"]) or (have := _about(o.title)) & want or have == want]
        letter = re.search(r"\bletter\b", r["title"], I) and _letters(plan)
        return "unsure" if same or letter or _books(r["title"]) and (follow_up or "").strip() else "new"
    if r["list"] == "medications":
        same = [m for m in medications if _related(m.name, r["name"])]
        if any((sr.words(m.name), m.eye, sr.words(m.sig)) == (sr.words(r["name"]), r["eye"], sr.words(r["sig"])) for m in same):
            return "there"
        return "unsure" if same else "new"
    if r["list"] == "plan":
        if paper := paper_words.read(r["text"], paper_words.ANY_DAY):
            same = [p for p in paper_words.read("\n".join([plan or "", *(o.title for o in orders)]), paper_words.ANY_DAY) if paper_words.same(p, paper[0])]
            return "new" if not same else "there" if all(p[k] == paper[0][k] for p in same for k in ("days", "starts", "ends", "limits", "eye")) else "unsure"
        if not (want := next(iter(_letters(r["text"])), None)):      # a sentence of the doctor's own saved plan
            return "there" if any(sr.words(x) == sr.words(r["text"]) for x in plan_sentences(plan)) else "new"
        have = _letters(plan)
        return "there" if any(w["key"] == want["key"] for w in have) else "unsure" if any(re.search(r"\bletter\b", o.title, I) for o in orders) else "new"
    if any(_books(o.title) for o in orders):
        return "unsure"
    have, want = returns.return_days(follow_up, plan), returns.return_days(r["text"], None)
    if not have:
        return "there" if follow_up and sr.words(follow_up) == sr.words(r["text"]) else "unsure" if (follow_up or "").strip() else "new"
    return "there" if len(have) == len(want) and all(map(returns.same_visit, have, want)) else "unsure"


def place(found: list[dict], *, medications=(), orders=(), follow_up: str | None = None, plan: str | None = None) -> list[str]:
    """"new" | "there" | "unsure" for each row, beside what the note holds already."""
    return [_placed(r, medications=medications, orders=orders, follow_up=follow_up, plan=plan) for r in found]


def _stands(text: str, sentence: str) -> int:
    """Where the sentence stands by itself in the text, word for word and only once; else -1."""
    at = text.find(sentence)
    if at < 0 or text.find(sentence, at + 1) >= 0 or not re.search(r"(?:^|[.?!;]|\n)\s*$", text[:at]) or not re.match(r"\s|$", text[at + len(sentence):]):
        return -1
    return at


_PLAN = re.compile(r"^\W*(?:(?:treatment )?plan|recommendations?|p)\s*:|^\W*(?:please )?(?:continue|start|begin|prescribe|add|schedule|book|order|refer|stop|hold|switch|change|taper|increase|decrease|return)\b", I)
_OVER = re.compile(r"\b(?:s/p|status post|post[ -]?op\w*|(?:after|since|following|history of|had|prior|previous) .*|\w+ (?:days?|weeks?|months?|years?) (?:ago|after))\b", I)


def said_before(found: list[dict], text: str | None) -> bool:
    """Was another wish about the same thing dictated as well ("Plan: timolol twice a day left eye.", then "right eye" is pressed; "stop timolol"; "Plan: cataract surgery right eye.")?
    The review holds a thing for filed once it stands in the note for either eye, so the pressed one would answer for the other. Read together they are asked about. No list of verbs
    says what a wish is, so the same drug, operation or laser counts wherever it is named (an operation that is over does not), everything else from the plan on."""
    plan = False
    for a, b in sr.sentences(text or ""):
        s = text[a:b]
        plan = plan or bool(_PLAN.search(s))
        if _clash(s, found) or plan and re.search(r"\bextend\b|\bno (?:neuro)?(?:imaging|surgery|laser|referral|drops)\b", s, I) or plan and _speaks(s, found, before=True) and not _harmless(s, found):
            return True
        named = [s[i:j] for i, j, *_ in own_words.drugs_said(s)]
        for x in found:
            if x["list"] == "medications" and any(_related(n, x["name"]) for n in named) or x["list"] == "orders" and x["kind"] == "procedure" and (plan or not _OVER.search(s)) and _CARED.search(s) and (_things(x["title"]) & _things(s) or not _things(s) & _things(_OPERATIONS)):
                return True
    return False


def _rows(s: str) -> list[dict]:
    return [own] if (own := own_row(s)) else rows(s) or []


def plan_sentences(plan: str | None) -> list[str]:
    return re.split(r"(?<=[.!?])(?<!\b[DM][rs]\.)(?<!\bdr\.)(?<!\bMrs\.)\s+", plan or "")


def take(text: str, told: list[str]) -> tuple[str, list[str]]:
    """The dictation without the pressed sentences whose rows can be filed, and those sentences. What is said later may still change one: then it stays."""
    out, kept, own = text, [], [s for s in dict.fromkeys(told) if own_row(s)]
    for s in dict.fromkeys(told):
        if s not in own and rows(s) and _stands(text, s) >= 0:
            kept.append(s)
    for s in list(kept):      # what was said behind it, without the other pressed ones: those were seen as they are
        behind = text[_stands(text, s) + len(s):]
        for x in kept:
            behind = behind.replace(x, " ")
        if against(rows(s), behind) or said_before(rows(s), text[:_stands(text, s)]):
            kept.remove(s)
    for s in kept:
        at = out.find(s)
        out = out[:at] + out[at + len(s):].lstrip(" ")
    return (out, [*kept, *own]) if re.search(r"\w", out) else (text, own)


def _taken_over(x: dict, r: scribe.ScribeResult) -> bool:
    """Was something like this row of the doctor's own plan dictated as well? Then the dictated one stands. Two scans are two orders, unless they are the same thing."""
    if place([x], medications=r.medications, orders=r.orders, follow_up=r.follow_up, plan=r.findings.plan_text) != ["unsure"]:
        return False
    return x["list"] != "orders" or any(_things(o.title) == _things(x["title"]) and _eyes(o.eye) & _eyes(x["eye"]) for o in r.orders)


def unsure(r: scribe.ScribeResult, told: list[str]) -> list[str]:
    """The pressed sentences for which something like it stands in the draft already. The rows of an own plan stood on one card together (two steps of a steroid, OCT of the nerve
    and of the macula), so they are compared with what was dictated, never with each other."""
    back = [s for s in told if (x := own_row(s)) and _taken_over(x, r)]
    r = r.model_copy(deep=True)
    for s in told:
        if s not in back and (x := own_row(s)):
            _put(r, [x], ["new"])
    for s in told:
        if own_row(s):
            continue
        found = _rows(s)
        if "unsure" in (at := place(found, medications=r.medications, orders=r.orders, follow_up=r.follow_up, plan=r.findings.plan_text)):
            back.append(s)
        else:
            _put(r, found, at)
    return back


def _put(r: scribe.ScribeResult, found: list[dict], at: list[str]) -> None:
    for x, where in zip(found, at):
        if where == "there":
            continue
        if x["list"] == "orders":
            r.orders.append(scribe.Order(kind=x["kind"], title=x["title"], eye=x["eye"]))
        elif x["list"] == "medications":
            r.medications.append(scribe.MedDraft(name=x["name"], eye=x["eye"], sig=x["sig"]))
        elif x["list"] == "follow_up":
            r.follow_up = x["text"]
        else:
            have = (r.findings.plan_text or "").rstrip()
            r.findings.plan_text = f"{have}{'' if not have or have[-1] in '.!?' else '.'} {x['text']}".strip()


def file(r: scribe.ScribeResult, told: list[str]) -> scribe.ScribeResult:
    r = r.model_copy(deep=True)
    for s in told:
        found = _rows(s)
        _put(r, found, place(found, medications=r.medications, orders=r.orders, follow_up=r.follow_up, plan=r.findings.plan_text))
    return r


class Said(str):
    """The text of said(). `dictated`: how much of it is the dictation. What was told stands behind the plan, and belongs to no plan."""
    dictated: int


def said(masked: str, *lists) -> str:
    """The dictation and the pressed sentences, for the drug check: an allergy or a disease named in either counts."""
    out = Said("\n".join([masked, *dict.fromkeys(s for told in lists for s in told or [] if not own_row(s))]))
    out.dictated = len(masked)
    return out


def of(drafted, mine) -> list[str]:
    """All sentences that were pressed: before the note was made, and since."""
    return list(dict.fromkeys([*(drafted or []), *getattr(mine, "told", [])]))


def again(text: str, told: list[str], transcript: str, drafted: dict, working: dict | None) -> tuple[str, list[str]]:
    """The note is made again: the sentences pressed for the last one stand in no dictation, so they are put back behind the words that note was made from. What was
    said since then still comes after them, and may change them. A new draft replaces what was corrected by hand, as it does for dictated words; only a sentence
    of which nothing stands any more stays out: it was taken out. A row of the doctor's own plan comes back only as it was filed: one that was changed or taken out does not."""
    c = working or drafted
    parts = lambda t: [sr.words(x) for x in re.split(r"(?<=[.!?;])\s+|\n+", t or "") if x.strip()]      # noqa: E731
    spoken = lambda s, words: all(x in parts(words) for x in parts(s))      # noqa: E731  whole sentences: "Her sister has asthma." does not hold "Has asthma."
    orders, meds = [scribe.Order(**o) for o in c.get("orders") or []], [scribe.MedDraft(**m) for m in c.get("medications") or []]
    def stands(s: str) -> bool:
        if not (found := _rows(s)):
            # a fact about the patient ("He is allergic to sulfa.", told_facts.py) files no row and is not lost with the old note; but where that note was made from its words, the text decides: deleted or corrected there, it is over
            return own_row(s) is None and not s.startswith("{") and not spoken(s, transcript)
        at = set(place(found, orders=orders, medications=meds, follow_up=c.get("follow_up"), plan=(c.get("findings") or {}).get("plan_text")))
        return at == {"there"} if own_row(s) else at != {"new"}
    back = [s for s in dict.fromkeys([*(drafted.get("told") or []), *((working or {}).get("told") or [])]) if s not in told and s not in text and not (own_row(s) is None and not _rows(s) and spoken(s, text)) and stands(s)]
    told, back = [*(s for s in back if own_row(s)), *told], [s for s in back if not own_row(s)]
    if not back:
        return text, told
    same = os.path.commonprefix([text, transcript or ""])
    at = len(same) if same == transcript else max((m.end() for m in re.finditer(r"[.?!]\s+", same)), default=0)
    return "\n".join(x for x in (text[:at].rstrip(), " ".join(back), text[at:].lstrip()) if x), [*back, *told]


def without(f: scribe.Exam, told: list[str]) -> scribe.Exam:
    """The findings without the pressed lines of the plan ("Letter to his PCP.")."""
    texts = [k[1] for k in answered(told) if k[0] == "plan"]
    if not texts:
        return f
    return f.model_copy(update={"plan_text": " ".join(x for x in plan_sentences(f.plan_text) if tuple(sr.words(x)) not in texts) or None})


def less(r: scribe.ScribeResult, told: list[str]) -> scribe.ScribeResult:
    """The draft without its pressed rows: nobody dictated them, so they are not compared with the dictation."""
    if not (keys := answered(told)):
        return r
    return r.model_copy(update={
        "orders": [o for o in r.orders if not is_told(keys, "orders", o)], "medications": [m for m in r.medications if not is_told(keys, "medications", m)],
        "follow_up": None if is_told(keys, "follow_up", r.follow_up) else r.follow_up, "findings": without(r.findings, told)})


_EYES = {"OD": ", right eye", "OS": ", left eye", "OU": ", both eyes", "NA": ""}


def label(r: dict) -> str:
    """The row in plain words, as it will stand."""
    if r["list"] == "medications":
        return f"Prescribe {r['name']}{_EYES[r['eye']]}: {r['sig']}"
    if r["list"] == "plan":
        return r["text"].rstrip(".")
    if r["list"] == "follow_up":
        return r["text"]
    asked = _STAFF.fullmatch(r["title"])
    if asked or r["kind"] == "referral" and plan_lines.errand(r["title"]) or _DILATE.fullmatch(r["title"]):
        what = r["title"][asked.start("what"):] if asked else r["title"][0].lower() + r["title"][1:]
        return f"Task for the {'front desk' if r['kind'] == 'referral' else 'technician'}: {what}"
    return f"{'' if r['kind'] == 'referral' or r['title'].startswith('Repeat') else 'Order: '}{r['title']}{_EYES[r['eye']]}"


class Told(BaseModel):
    words: Sentence
    medications: list[scribe.MedDraft] = []
    orders: list[scribe.Order] = []
    follow_up: str | None = None
    plan_text: str | None = None
    said_after: str | None = Field(None, max_length=100000)      # what was dictated behind it before there was a note


def look(body: Told) -> dict:
    """What a press on this sentence files. Stores nothing. rows [] = read the sentence like dictated words."""
    found = rows(body.words)
    if not found or against(found, body.said_after) or said_before(found, body.plan_text):
        return {"rows": []}
    at = place(found, medications=body.medications, orders=body.orders, follow_up=body.follow_up, plan=body.plan_text)
    if "unsure" in at:
        return {"rows": []}
    return {"rows": [{**r, "label": label(r), "there": a == "there"} for r, a in zip(found, at)]}
