"""A doctor's own plans (migration 060): "Save this plan as my dry eye plan", and at another visit "my dry eye plan".

What is kept is the ROWS of a finished note, because a plan read again from its words is mostly a question: its prescriptions, orders, return visit and the sentences of
its plan. One card shows them, one press files the ticked ones as the physician's own entries, the way of told.py (`token`: the row itself travels in `told`).
The routes are in own_plan_routes.py; here is what they decide.

Rules
- Nothing exists until the doctor saves one, and nobody else sees it. It is never offered by itself and never chosen from a diagnosis: only its name brings it.
- No eye is kept. Rows that have one ask for it once; words that say something of their own for each eye are left out. No treatment, refill or billing code is ever in a plan.
- No patient gets into a plan. What surely is about one is left out and named (`why_not`). No list of such words is complete ("Peggy puts them in", "at the bakery"), so a
  line is TICKED only when every word of it is known (`unknown`: directions, tests, services, general advice). To tick more, add words, never relax that.
- Not offered at the next patient: what stands in the note already, a drug that is on the medication list, a drug a label rules out for this chart.
- What was said today about the same thing wins (`heard`): the row is shown with the sentence, and is not ticked. What is not surely about something else stands beside the
  card (`also`). Said after the press, it is ONE question before signing, however many sentences
  and rows it holds (`contradicted`): the token of a row carries the marks of all sentences that stood on the card, so only what was not there is asked about.
"""
import functools
import hashlib
import json
import re
import unicodedata
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import cds, deid, drug_check, order_eye, own_words, plan_lines, returns, said_findings, scribe
from . import scribe_review as sr
from . import told

I = re.I
MOST, LONG, SHOWN = 12, 250, 14          # rows of one plan, characters of one, sentences of today on one card


class Row(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    list: Literal["medications", "orders", "follow_up", "plan"]
    kind: Literal["imaging", "referral", "test"] | None = None
    title: str | None = Field(None, min_length=2, max_length=LONG, pattern=r"\w")
    name: str | None = Field(None, min_length=2, max_length=LONG, pattern=r"\w")
    sig: str | None = Field(None, max_length=LONG)
    text: str | None = Field(None, min_length=2, max_length=LONG, pattern=r"\w")
    eyed: bool = False

    @model_validator(mode="after")
    def whole(self):
        need = {"medications": {"name", "sig"}, "orders": {"kind", "title"}}.get(self.list, {"text"})
        if {k for k in ("kind", "title", "name", "sig", "text") if getattr(self, k) is not None} != need or self.eyed and "text" in need:
            raise ValueError("a row of a plan is one prescription, order, return visit or sentence")
        if len(token(self.line("OU"), *map(str, range(SHOWN)))) > told.LONG:
            raise ValueError("this line is too long")
        return self

    def kept(self) -> dict:
        return self.model_dump(exclude_none=True, exclude_defaults=True)

    def line(self, eye: str | None) -> dict:
        """As a row of a note (told.py)."""
        r = {k: v for k, v in self.model_dump(exclude_none=True).items() if k != "eyed"}
        return r if self.text is not None else {**r, "eye": (eye or "NA") if self.eyed else "NA"}


def _words(sentence: str) -> str:
    """A sentence by its words, with or without the heading it was dictated under."""
    return " ".join(sr.words(re.sub(r"(?i)^\W*(?:assessment|impression|plan|follow[ -]?up)\s*[:,.-]\s*", "", sentence)))


def _mark(sentence: str) -> str:
    return hashlib.sha256(_words(sentence).encode()).hexdigest()[:8]


def token(line: dict, *shown: str) -> str:
    """The entry in `told` that says: the physician pressed exactly this row of their own plan. shown: the sentences of today that stood on the card then (only their marks
    travel, so that the same words are not asked about again)."""
    return json.dumps({"own_plan": " ".join(dict.fromkeys(_mark(x) for x in shown)), **line}, ensure_ascii=False)


_NOTHING = scribe.Billing(visit_code=scribe.Code(code="92012", description="", modifiers=[]), procedures=[], diagnostics=[], icd10_codes=[], ncci_flags=[])


def label(line: dict) -> str:
    return f"Return visit: {line['text']}" if line["list"] == "follow_up" else told.label(line)


# ---------- names ----------
_LEAD = re.compile(r"^(?:(?:my|the|a|an|our|own|usual|regular|standard|normal|new)\s+)+", I)
_TAIL = re.compile(r"(?:(?:^|\s+)(?:plan|set|protocol|template))+$", I)
_NAMED = re.compile(r"[\w][\w '’&/+().,-]*", re.UNICODE)


def cleaned(name: str) -> str:
    """"my usual dry eye plan" -> "dry eye"."""
    t = " ".join((name or "").split()).strip(" .,;:“”\"'")
    return _TAIL.sub("", _LEAD.sub("", t)).strip()


def key(name: str) -> str:
    """One name however it is written: "Dry-eye", "dry eyes" (the same as flat() in web/lib/assistant/ownPlans.ts). "Step 1.5" is not "step 15"."""
    t = "".join(c for c in unicodedata.normalize("NFKD", name.casefold()) if not unicodedata.combining(c))
    return "".join(re.sub(r"(?<=[a-z]{3})s$", "", w) for w in re.findall(r"\d+(?:\.\d+)*|[^\W\d_]+", t.replace("’", "").replace("'", "")))


# ---------- whose words they are ----------
# one person: said of this patient, true of no other one
_PERSON = re.compile(r"\b(?:she|he|her|hers|him|his|herself|himself|mr|mrs|ms|miss|mister|wife|husband|spouse|partner|daughters?|sons?|mother|father|mom|mum|dad|parents?|sister|brother|family|children|grand\w+|aunt|uncle|cousin|niece|nephew|friend|neighbou?r|caregiver|"
                     r"years?[ -]old|y/?o|husband's|wife's)\b", I)
_COUNT = re.compile(r"\b(?:ice packs?|baby shampoo|stress (?:adherence|compliance|importance)|low[- ](?:salt|sodium)|preservative[- ]free)\b|\b\d+(?:[.,/-]\d+)*\s*(?:-?\s*(?:to|or)\s*\d+\s*)?(?:x|times?|drops?|gtts?|minutes?|mins?|hours?|hrs?|days?|weeks?|wks?|months?|mos?|years?|yrs?|seconds?|secs?|degrees?|%|percent|mg|mcg|ml|cc|units?|iu|grams?|g)(?!\w)|\bomega[- ]?3s?\b|\b20[ /-]20[ /-]20\b|\bspf \d+|\b(?:q|every )\d+\b", I)
_MONTH = re.compile(r"\b(?:january|february|march|april|june|july|august|september|october|november|december|(?:mon|tues|wednes|thurs|fri|satur|sun)days?|(?:on|in|until|by|of) may|today|tomorrow|tonight|yesterday|christmas|thanksgiving)\b", I)


def _plain(w: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", w.casefold()) if c.isalpha())


def _names(e) -> set[str]:
    """Every name of the patient, former ones too, also as one word: "O'Brien", "De La Cruz" is "Delacruz"."""
    out = set()
    for part in f"{e['first_name']}\n{e['last_name']}".split("\n"):
        words = [x for w in part.split() for x in (w, *re.split(r"[-'’]", w))]
        out |= {_plain(w) for w in words} | {_plain(part)}
    return {w for w in out if len(w) > 1}


def about_patient(text: str, e) -> str | None:
    """Why these words may say who the patient is."""
    mine = _names(e)
    for n, m in enumerate(re.finditer(r"[^\W\d_]+(?:['’-][^\W\d_]+)*", text)):
        w = _plain(m[0])
        for x in {w, w.removesuffix("s"), *map(_plain, re.split(r"['’-]", m[0]))} & mine:
            if x not in _VOCABULARY or n and m[0][0].isupper():      # "once a day" is no word about Doris Day
                return f"“{m[0]}” is a name of this patient"
    bare = re.sub(r"\b20[ /-]20[ /-]20\b", "rule", text)
    if "[" in text or deid.mask(bare, *(" ".join(w for w in re.findall(r"[^\W\d_]+", e[k]) if _plain(w) not in _VOCABULARY) for k in ("first_name", "last_name")), e["dob"]) != bare:
        return "it holds a name, a date or a number of one person"
    if m := _PERSON.search(text):
        return f"“{m[0]}” is about one person"
    return None


# ---------- known words: a line made of these alone is ticked when a plan is saved ----------
_UNIT = re.compile(r"\b\d+(?:[.,/]\d+)?\s*(?:-|to|or)?\s*(?:\d+(?:\.\d+)?)?\s*(?:%|x\b|(?:mg|mcg|ml|g|gram|unit|iu|cc|day|week|wk|month|mo|hour|hr|h|minute|min|time|drop|tablet|capsule|pill|inch)s?\b)|\bq ?\d+ ?(?:h|hours?)?\b|\b\d{1,2}\b", I)
_SIG = told._SIG | frozenset("""taper tapering tapered then stop each eye eyes both affected weekly biweekly wk wks mo mos hr hrs hourly nightly first next last q h qh qday qweek q2h qod qac hs ac pc gtts drops drop apply instill place use take insert thin small layer strip lid lids lashes margin eyelid eyelids skin upper lower
    under tongue preservative free up maximum max least total dose doses pill pills until gone healed clear finished finish course loading start starting by per that dissolved water full glass empty stomach morning evening noon midday breakfast lunch dinner supper bed sleep off on wait minutes minute min apart between
    after before use directed thereafter afterwards finally fifteen twenty thirty sixty margins""".split()) - {"directed"}
_FORM = frozenset("""drop drops eye ophthalmic solution suspension ointment gel gtt tablet tablets tab tabs capsule capsules cap caps pill pills cream lotion foam wipes spray emulsion preservative free pf xr er sr dr la ds acetate sodium hcl hydrochloride maleate tartrate phosphate sulfate calcium magnesium
    potassium hyclate monohydrate generic brand vitamin vitamins dosepak pack dose oral oil fish omega and with lubricating lubricant artificial tears tear advanced plus ultra complete pm mild forte lid scrubs scrub cleanser""".split())
_ORDER = told._VISIT_WORDS | frozenset("""order get obtain do run perform schedule book both eye eyes next visit yearly annually every weeks week months month days day year years each time in at with without the patient dilate dilated plates plate color vision differential panel level levels serum free t3 t4 total count
    refer referral send letter to primary care doctor pcp physician specialist evaluation screening smear gram stain and fungal bacterial viral acanthamoeba antibody antibodies receptor quantiferon gold titer reflex calculation calculations iol osmolarity tearlab inflammadry meibography lissamine rose bengal fluorescein staining
    ultrasound posterior anterior segment ubm hrt gdx electroretinogram erg mferg multifocal vep perimetry humphrey goldmann confrontation keratometry autorefraction aberrometry corneal tomography pentacam a-scan b-scan glare contrast sensitivity test acuity stereo cover worth""".split())
_BACK = told._VISIT_WORDS | told._SIG | frozenset("""return rtc follow f/u fu back see recheck come visit week weeks wk wks mo mos month months year years yr day days next sooner earlier if worse worsening any problems problem symptoms changes needed prn as or then and the patient have bring with without dilation dilate dilated undilated both eyes
    annual annually yearly later than no more tomorrow""".split())
_ADVICE = frozenset("""for current drive driving drink at home out swim recheck lens-free if until a about above advised advice after again all always amsler an and annual annually answered any apart apply around as ask at avoid avoidance away back be bed bedroom bedside bedtime before below bending benefits benign between blink blinking both bottle bottles breaks breathable bruder but by call care case cases cessation
    change changes clean cleaning clear clears cleanser clinic close closed cloth clouding cold come common compliance compress compresses computer consistent contact contacts contagious continue control cool cosmetics counseled counseling course cover curtain daily damp dark day days decrease decreased decreasing detachment diet dilated discard discharge discussed
    disposable do don't dosing double drainage dry drops drop during dust each education elevate elevated emergency emergently emphasized encourage encouraged endophthalmitis enough environment eventually every evening exam examination exercise exercises explained expected exposure eye eyelid eyelids eyes eyewear face fan fans few finish finished five
    flashes flaxseed floaters flourescent food foods four frequent frequently from full full-time gentle gently get give given glare glass glasses goggles good grid ground hand handout hands handwashing hat have head healed healthy heat heating heavy help history hot hour hours how humidifier humidity hygiene ice if immediately importance in increase increased indoors infection
    information instructed instructions intake irritation is it itching keep leafy least leaflet lens lenses lid lids lifestyle lifting light lightly lights limit line lines long loose loss lower lubricate lubrication lying make makeup mask massage may meals mild minimize minutes moist moisture monitor monitoring monthly more morning most natural near needed never new night nightly no not note nothing
    observation observe occlusion of off office often on once one only onset open oral other out outdoor outdoors over overnight overwear oz pads pain part patch patching patient pillow pillows pillowcase pillowcases plenty position possible practice precautions pressing pressure prevent prevention prism prn proper protection protective provided punctal questions quit rag reading reassurance reassured recommend recommended recurrence red reduce reduced regular regularly remove removal
    replace report rest return reviewed right risks rub rubbing rule running rush safety salt screen screens scrub scrubs seconds sensitivity shake share sharing shampoo shield shielding shields should shower sign signs sleep sleeping sleep-in smoking soaks soap sooner spf sports stay sterile stop straining strain strenuous strict sudden sun sunglasses sunlight
    support swelling swim swimming symptom symptomatic symptoms take tap tape taping tear tears ten than the then thirty three tight time times tinted to towel towels treatment twenty twice two type understanding understands use using uv vegetables verbal vision visual wait warm warned warning warnings warmth wash washcloth washing water watch wear wearing weekly weight well wet when while wide wind wipe wipes with without worse worsen worsening
    worsens written yearly you your handouts sugar blood glucose sodium caffeine hydration hydrate fluids nutrition omega-3 omega-3s omega-3 fish oil supplements supplement leaves greens spinach kale antioxidants vitamins 20-20-20 spf degrees minute second seconds retinal adherence importance missed loss vacuum allergens pollen pets indoors filter filters towel separate sharing shared until feel
    decongestants antihistamines artificial preservative free chlorinated pools lakes hot tubs tub bath steam sauna eyedrops techniques technique instillation demonstrated demo squeeze squeezing press lashes lash gel cream ointment lubricating plastic wrap bubble keep airflow vents vent air conditioning conditioner car blowing directly redness blurry blurred persistent persists improves improve progression keeping
    activity activities bend lift nose blow blowing cough constipation counter reader readers part-time or week weeks old check follow eat green getting even feels feel feeling diagnosis alternatives printed bandage chamber polycarbonate mediterranean tea tree hypochlorous acid throw """.split())
_VOCABULARY = _SIG | _FORM | _ORDER | _BACK | _ADVICE


# general advice says what to do; "Smoking for years", "Only one good eye" tell of a patient in words that are all known
_ADVISES = re.compile(r"\b(?:use|avoid|(?<!lens )(?<!lenses )wear|wash|call|keep|return|protect|stop|continue|apply|take|rest|sleep|elevate|limit|reduce|decrease|increase|eat|follow|check|do not|don't|no (?!questions?\b)\w+|discard|dispose|replace|clean|shake|wait|blink|tape|patch|monitor|rinse|lubricate|discuss\w*|"
                      r"explain\w*|review\w*|recommend\w*|advis\w*|counsel\w*|encourag\w*|emphasi\w*|reassur\w*|educat\w*|instruct\w*|observ\w*|stay|compress(?:es)?|hygiene|scrubs?|wipes|artificial tears|humidifiers?|goggles|sunglasses|shields?|pads?|ice|tears|precautions|warnings?|handouts?|leaflets?|"
                      r"rule|breaks|vitamins|supplements?|diet|exercises|occlusion|grid|glasses full[- ]time|protection|protective|elevat\w*|(?:annual|yearly) dilated|adherence|drink|questions answered|tinted|prism)\b", I)


def _left(text: str, known: frozenset) -> list[str]:
    return [w for w in dict.fromkeys(re.findall(r"[^\s,.;:()/!]+", text)) if w.strip("-'’&+") and w.lower().strip("-'’") not in known]


def unknown(r: Row) -> list[str]:
    """The words of this row that are no known directions, test, service or general advice: they may be about one patient."""
    if r.list == "medications":
        name = r.name
        for a, b, _ in sorted(own_words._drugs(name), reverse=True):
            name = f"{name[:a]} {name[b:]}"
        return [*_left(_UNIT.sub(" ", name), _FORM), *_left(_UNIT.sub(" ", r.sig), _SIG)]
    if r.list == "orders":
        t = told._SERVICE.sub(lambda m: m[0] if re.search(r"\bdr\b", m[0], I) else " ", r.title)
        return _left(told._TIME.sub(" ", told._THING.sub(" ", t)), _ORDER)
    if r.list == "plan" and not _ADVISES.search(r.text):
        return [r.text.rstrip(".")]
    return _left(_UNIT.sub(" ", _COUNT.sub(" ", r.text)), _BACK if r.list == "follow_up" else _ADVICE)


# ---------- what may be kept ----------
_ONE_EYE = re.compile(rf"(?P<both>\b(?:both|each) eyes?\b)|{told._EYE.pattern}", I)
_BOTH = re.compile(r"[,;]?\s*\b(?:(?:in|to|for|on|of)\s+)?(?:both|each) eyes?\b", I)
_SEE = re.compile(r"\b(see|bring|have|get|recheck|dilate)\s+(?:her|him)\b", I)
# what was found or done today, or what this patient has: false at the next one
_TODAY = re.compile(r"\b(?:performed|removed|taken|injected|completed|placed|done|inserted|obtained|dilated(?! (?:exam|eye|fundus))|tolerated|complications?|measured|was|were|has|had|have been|today's|spots|new glasses|glasses prescription)\b", I)
_HISTORY = re.compile(r"\b(?:asthma|copd|allerg(?:y|ic|ies)|heart (?:block|failure|disease)|diabet\w*|pregnan\w*|kidney|renal|a1c|stable|unchanged|improv(?:ed|ing)|worsen(?:ed|ing)|resolved|healed|controlled|at (?:target|goal))\b", I)
_PRN = re.compile(r"\b(?:(?:as|if|when) needed|prn)\b", I)
_NO_SIDE = re.compile(r"\b(?:dry|red|pink|lazy|watery|itchy|no|avoid|the|your) eyes?\b(?! (?:reversed|swapped|switched|on|that|with))|\beyes?(?=[ -](?:rubbing|shields?|patch\w*|make-?up|drops?|exercises?|strain|protection|wear|masks?|lashes|lids?|hygiene|infection|exam)\b)|\beyes\b(?! (?:reversed|swapped|switched))", I)
_TREATED = re.compile(rf"{told._CARED.pattern}|{plan_lines.SURGERY.pattern}|\binject|\bimplant|\bplugs?\b|\bintravitreal|\bbiops|\bepilat|\bpterygi|\bphotocoag|\bphotodynamic|\bpdt\b|\bpneumatic|\bretinopexy|\bbotox|\bbotulinum|\bdysport|\bbuckl|\bdebrid|\bpunctal cautery|\bprobing|\bchalazi\w+ (?:remov|excis|incis)|\bneedling", I)
_PAPER = re.compile(r"\b(?:refills?|refilled|prescri\w+|prior auth\w*|authori[sz]ation|bill(?:ing)?|cpt|modifiers?|\d{5}[a-z]?)\b", I)
_UNDONE = re.compile(r"\b(?:stop|hold|held|discontinue|d/?c|quit|finish(?!ed)|decrease|reduce|increase|switch|change|resume|restart|as directed|as before|as (?:she|he|patient) (?:is|was|does)|same|unchanged|continue|keep)\b", I)
_THEN_STOP = re.compile(r"\b(?:then|and(?: then)?|,)\s*(?:stop|discontinue|off)\b", I)
_FOR = re.compile(r"\b(?:for|x)\s+(?:(?:at least|about|the|first|next)\s+)*(?:\d+|an?|one|two|three|four|five|six|seven|ten)(?:\s*(?:-|to|or)\s*\w+)?[ -](?:days?|weeks?|wks?|months?|hours?)\b", I)


def _eyes_in(text: str) -> list[str]:
    return ["OU" if m["both"] or m["ou"] else "OD" if m["od"] else "OS" for m in _ONE_EYE.finditer(text or "")]


def _eye_trouble(text: str, eye: str, oral: bool = False) -> str | None:
    """Would the words say something else once their eye is taken out? "Four times a day right eye, twice a day left eye", "40 mg od" of a tablet."""
    seen = _eyes_in(text)
    if re.search(r"\bod\b", text, I) and (oral or eye == "NA"):
        return "“od” may mean once a day here"
    if len(seen) > 1 or seen and eye != "NA" and seen[0] != eye or seen and re.search(r"\b(?:only|except|but|not)\b", text, I):
        return "it says something of its own about an eye"
    return None


def why_not(r: Row, e) -> str | None:
    """Why this row is never kept. None: it may be, when the doctor ticks it."""
    text = " ".join(x for x in (r.title, r.name, r.sig, r.text) if x)
    if why := about_patient(text, e):
        return why
    if (m := _MONTH.search(text)) and not (r.list == "follow_up" and m[0].lower() == "tomorrow"):
        return f"“{m[0]}” is a day"
    if order_eye._EYEISH.search(order_eye._NO_SIDE.sub(" ", _NO_SIDE.sub(" ", text))) or r.list == "medications" and re.search(r"\bo[dsu]\b", r.sig, I):
        return "it names an eye in its words"
    if r.list != "medications":
        if _TREATED.search(text):
            return "treatments are ordered for one patient at a time"
        if m := _PAPER.search(text):
            return f"“{m[0]}” belongs to one patient's prescriptions or bill"
    if r.list == "orders" and (d := own_words._drugs(text)) and not told._THING.search(text):
        return f"it names a drug ({d[0][2]}): a drug is kept as a prescription only"
    if r.list in ("plan", "follow_up") and re.search(r"\d", _COUNT.sub(" ", text)):
        return "it holds a number of this patient"
    if r.list == "medications":
        if m := _UNDONE.search(_THEN_STOP.sub(" ", r.sig)):
            return f"“{m[0]}” is about what this patient takes now"
        if not re.search(r"\w", r.sig):
            return "it has no directions"
    if r.list == "follow_up" and not returns.return_days(r.text, None) and not _PRN.search(r.text):
        return "it names no time for a visit"
    if r.list == "plan":
        if not all(w.lower() in _ADVICE for w in re.findall(r"[^\W\d_]+", text)) and own_words.drugs_said(text):
            return "it names a drug: a drug is kept as a prescription only"
        if returns.return_days(None, _FOR.sub(" ", text)):
            return "a return visit is kept from the follow-up only"
        if m := _HISTORY.search(text) or _TODAY.search(text):
            return f"“{m[0]}” is about this patient today"
        if re.search(r"\bdr\b", text, I) or plan_lines.lines(text, text, text, [], _NOTHING):
            return "somebody has to be told about it: that is kept as an order only"
    return None


def _without_eye(text: str) -> str:
    return " ".join(re.sub(r"\s+([,.;])", r"\1", told._EYE.sub(" ", _BOTH.sub(" ", text or ""))).split()).strip(" ,;")


class Note(BaseModel):
    """The note on the screen."""
    model_config = ConfigDict(extra="forbid")
    medications: list[scribe.MedDraft] = []
    orders: list[scribe.Order] = []
    follow_up: str | None = Field(None, max_length=20000)
    plan_text: str | None = Field(None, max_length=20000)
    assessment_text: str | None = Field(None, max_length=20000)


_OFTEN = re.compile(r"\b(?:daily|nightly|bid|tid|qid|qhs|hourly|prn|once|twice|times|bedtime|every|q ?\d+ ?h|(?:as|when|if) needed|at night|in the morning)\b", I)


def _parts(s: str, e) -> list[str]:
    """"Artificial tears four times a day both eyes, warm compresses twice a day.": a sentence that is refused only for its drug or eye, cut at its commas. Never one whose parts may
    hang together: "Hold off on warm compresses, lid scrubs, timolol.", "Lid scrubs, warm compresses, she forgets."."""
    if about_patient(s, e) or _AGAINST.search(s) or _UNDONE.search(s) or _TODAY.search(s) or _HISTORY.search(s) or re.search(r"\b(?:otherwise|except|but|then|when|because|since|as|defer|failed|need|discontinue)\b", s, I):
        return [s]
    parts = [x.strip(" .") for x in re.split(r",\s+", s)]
    # "Limit computer work, contact lens wear, timolol twice a day.": a part stands by itself only with directions of its own, and nothing unknown may stand anywhere
    alone = lambda x: _OFTEN.search(x) and not re.match(r"(?:and|or|to|with|for)\b", x, I) and (own_words.drugs_said(x) or not _left(_UNIT.sub(" ", _COUNT.sub(" ", x)), _ADVICE))      # noqa: E731
    return parts if len(parts) > 1 and all(map(alone, parts)) and any(own_words.drugs_said(x) for x in parts) else [s]


_ITEM = re.compile(r"^\s*(?:(?:[-*•–]|\(?\d{1,2}[.)])(?:\s+|$)|plan\s*:\s*)+", I)      # "1. ", "- ", "Plan: "
_HANGS = re.compile(r"\b(?:and|or|to|the|a|an|with|for|in|of|on|at|by|no|not|never|avoid|stop|hold|skip|except|but|if|when|until|then|do|don't|should|must|discontinue|declin\w*|refus\w*)\W*$", I)


def _lines(plan: str) -> tuple[list[str], list[str]]:
    """The lines of a typed plan, and apart from them those below a heading: "Avoid:", "Left eye:" or "Hold" belongs to every line of its list and stands in front of each."""
    below, lines, head, listed = [], [], None, False
    for x in plan.splitlines():
        item, x = bool(_ITEM.match(x)) and not re.match(r"\s*plan\s*:", x, I), " ".join(x.split())
        last = lines[-1] if lines and lines[-1][-1:] not in ".!?;" and head is None else None
        if not re.search(r"\w", x):
            head = None
            lines.append("")      # a new paragraph: nothing goes on over it
        elif re.fullmatch(r"\W*plan\s*:\s*", x, I):
            head = None
        elif x.endswith(":"):
            head, listed = x.rstrip(" :"), False
        elif head is not None and (item or not listed):
            below.append(f"{head}: {_ITEM.sub('', x)}")
            listed = listed or item
        elif last and not item and x[:1].islower():
            lines[-1] += " " + x      # the sentence goes on
        elif last and (item and not _ITEM.match(last) or _HANGS.search(last)):
            head, listed = _ITEM.sub("", lines.pop()), item
            below.append(f"{head}: {_ITEM.sub('', x)}")
        else:
            head = None
            lines.append(x)
    return below, [x for x in lines if x]


_SMALL = frozenset("taper continue start begin add keep use using take taking prescribe order get obtain return follow recheck see back come in for a an the of and to with at both eyes eye right left ou od os her him up visit check on labs please again".split())
_BODY = re.compile(r"\b(?:ct|cta|mri|mra|pet|head|chest|brain|orbits?|carotid|coronary|echo\w*|x-?rays?)\b", I)


def _drop(m) -> bool:
    """Is this a drop or an ointment, which needs an eye? A tablet does not, whatever the draft says."""
    return not own_words._oral(f"{m.name} {m.sig}") and (m.eye != "NA" or not re.search(r"\b(?:mg|mcg|tab\w*|cap\w*|pills?|mouth|po|orally|pak|dosepak|puffs?|inhale\w*|patch|skin)\b", f"{m.name} {m.sig}", I) and any(cds.DRUGS[i].risks or cds.DRUGS[i].bottle for i in cds.read(m.name).ingredients))


def keep(note: Note, e) -> dict:
    """The rows of this note that make a plan, each in the words that would be kept, and what stays out."""
    rows, left = [], []

    def add(what: str, make, why=None):
        try:
            r = None if why else make()
        except ValueError:
            why = "it cannot be kept as one line"
        if why := why or why_not(r, e):
            left.append({"label": what, "why": why})
        elif r not in rows:
            rows.append(r)

    for m in note.medications:
        add(label({"list": "medications", **m.model_dump()}), lambda m=m: Row(list="medications", name=_without_eye(m.name), sig=_without_eye(m.sig), eyed=_drop(m)),
            "a refill belongs to this patient's own list" if m.refill else _eye_trouble(f"{m.name} {m.sig}", m.eye, bool(own_words._oral(f"{m.name} {m.sig}")) or bool(re.search(r"\d ?mg\b", f"{m.name} {m.sig}", I))))
    for o in note.orders:
        add(label({"list": "orders", **o.model_dump()}), lambda o=o: Row(list="orders", kind=o.kind, title=_SEE.sub(r"\1 the patient", re.sub(r"^\W*(?:please )?(?:order|get|obtain) (?:an? )?(?=\w)", "", _without_eye(o.title), flags=I)),
                                                                          eyed=not told._ELSEWHERE.search(o.title) and not _BODY.search(o.title) and (o.eye != "NA" or bool(told._EYED.search(o.title)))),
            "treatments are ordered for one patient at a time" if o.kind == "procedure" else _eye_trouble(o.title, o.eye if o.eye != "NA" else (_eyes_in(o.title) or ["OU"])[0]))
    below, lines = _lines(note.plan_text or "")
    sentences = [t for x in lines for s in told.plan_sentences(_ITEM.sub("", x)) if re.search(r"\w", t := _ITEM.sub("", s).strip())]
    back = (note.follow_up or "").strip()
    if not returns.return_days(back, None) and not _PRN.search(back) and returns.return_days(back, note.plan_text):       # the visit that signing would book from the plan
        back = next((s for s in sentences if returns.return_days(None, s) and re.search(returns._RETURN, s, I)), back)
    if back:
        add(label({"list": "follow_up", "text": back}), lambda: Row(list="follow_up", text=_SEE.sub(r"\1 the patient", _BOTH.sub("", back)).strip()))
    # a sentence that says what a line above says already needs no line of its own
    held = {w for x in [*(r.model_dump_json() for r in rows), *(x["label"] for x in left), note.follow_up or ""] for w in sr.words(x)} | _SMALL
    for t in (x for s in sentences for x in _parts(s, e)):
        if not set(sr.words(t)) <= held:
            add(t, lambda t=t: _sentence(t))
    for t in below:      # kept with its heading and never ticked by itself
        add(t, lambda t=t: _sentence(t))
    if len(rows) > MOST:
        left += [{"label": label(r.line(None)), "why": f"a plan holds {MOST} lines"} for r in rows[MOST:]]
        rows = rows[:MOST]
    return {"rows": [{**r.kept(), "label": label(r.line(None)), "tick": not (new := unknown(r) or [w for w in below if r.list == "plan" and _words(w) == _words(r.text)]), **({"new": new[:4]} if new else {})} for r in rows], "left": left}


def _sentence(s: str) -> Row:
    t = _BOTH.sub("", s).strip()
    return Row(list="plan", text=t[:1].upper() + t[1:] + ("" if t[-1:] in ".!?" else "."))


# ---------- beside another patient ----------
_FILLER = frozenset("visual visit next use take continue start keep twice once daily day days times time every hour hours minutes week weeks month months apply avoid advised discussed recommend recommended patient eye eyes needed morning night bedtime per each with for and or as the".split())
# words that are about the medicines, or the tests, as a whole, and what makes such a sentence count: "She wants no drops."
_ANY = {"medications": re.compile(r"\b(?:drops?|drugs?|medic\w+|meds|steroids?|antibiotics?|ointments?|treat\w*|therapy|prescri\w+|bottles?|anything|beta[- ]?blockers?|prostaglandins?|nsaids?|anti[- ]?inflammator\w+|antivirals?|tears|preservatives?|pills?|tablets?)\b", I),
        "orders": re.compile(r"\b(?:test(?:s|ing)?|imaging|scans?|pictures?|photos?|labs?|blood ?work|work[- ]?up|referrals?|orders?|anything)\b", I)}
_AGAINST = re.compile(r"\b(?:no|not|never|none|nothing|without|\w+n't|cannot|stop\w*|hold\w*|skip\w*|avoid\w*|declin\w*|refus\w*|prefer\w*|instead|only|unless|if|until|wait\w*|observ\w*|off|allerg\w*|intoleran\w*|react\w*|burn\w*|sting\w*|stung|respon\w*|induced|side effects?|bother\w*|hates?|"
                      r"already|enough|too many|afford|cost\w*|expensive|elsewhere|other|another|different|same|change\w*|switch\w*|start\w*|continu\w*|refill\w*|went up|done|was|were|last|previous\w*|prior|tried|alone|first|later|away|leave|as they are)\b", I)
# said of the whole plan, whatever it holds
_NOTHING_NOW = re.compile(r"\b(?:hold(?:ing)? (?:off|on|everything)|come off (?:everything|all)|not (?:today|now|yet)|nothing (?:today|now|new|for now|more)|no (?:new )?treatment|no changes?(?=\W*$|,| (?:is |are |was |were )?(?:today|now|right now|at this (?:time|point)|for (?:now|the moment|the time being)|needed|necessary|required|indicated|made)\b| (?:in|to|with) (?:\w+ ){0,3}(?:plan|treatment|therapy|drops|medic\w+|meds|management|regimen))|change nothing|observ(?:e|ation)(?: only)?|just (?:watch|observe|monitor)|watch(?:ful)? wait\w*|hospice|comfort care|declin\w+|refus\w+|wants? to (?:wait|think)|think about it|"
                          r"defer\w*|postpone\w*|on hold|leave (?:it|things|everything)|stays? the same|(?:do|does) not want|doesn't want|don't want|at (?:target|goal)|discharged|discharge (?:her|him|from|home|(?:the )?patient)|discharge(?=\W*\Z)(?<=\Adischarge)|instead\W*$|rather|admit\w*|stay(?:s|ing)? (?:with|on)|one (?:drop|drug|thing) at a time|(?:wants?|prefers?) .{0,80} first)\b", I)
# whole sentences that are no news about any row (never when they name the row itself)
_PTS = r"(?:(?:she|he|the patient|patient|we|i) )?"
_FINE = re.compile(rf"\W*(?:no missed (?:drops|doses)|medications? (?:list )?reviewed|(?:new )?glasses prescription given|stable on treatment|no (?:eye )?drops at home|no new complaints|no (?:known )?(?:drug |medication )?allerg(?:y|ies)|nkda|"
                   rf"{_PTS}(?:is )?(?:does not use|does not take|not using|not taking|not on|never used|has never used) any (?:eye )?(?:drops|medications?)(?: now| yet| at home)?|(?:no previous|no prior) treatment|never treated(?: before)?|{_PTS}(?:has not tried|never tried) anything(?: yet| before)?|nothing tried(?: so far| yet)?|"
                   rf"{_PTS}(?:artificial tears|over[- ]the[- ]counter (?:drops|tears)|tears)(?: alone)? (?:did not|do not|are not|were not|have not|don't|didn't|aren't) (?:help|helping|helped|enough|been enough)(?: her| him)?(?: enough)?|"
                   rf"(?:let us|let's|{_PTS}(?:will |wants? to |would like to |agrees to )?)(?: ?(?:start|begin)) (?:the )?(?:treatment|today|treatment today|treatment now)|will treat|needs treatment(?: now| today)?|good candidate for drops|"
                   rf"{_PTS}(?:understands?|agrees?|is happy)(?: with)?(?: (?:the|this|it))?(?: (?:plan|diagnosis))?(?:,? and agrees)?|discussed the (?:diagnosis|findings|results)(?:,? (?:she|he) (?:agrees|understands))?|compliance is good|good compliance|dilated today|(?:she|he) (?:came|is here) with (?:her|his) (?:husband|wife|daughter|son|mother|father|sister|brother)|"
                   rf"(?:she|he) works at (?:a|the) computer(?: all day)?|(?:exam|cornea) (?:otherwise )?unchanged|(?:the )?(?:right|left) eye (?:is )?worse than (?:the )?(?:right|left)(?: eye)?|both eyes are affected(?:, (?:right|left) worse than (?:right|left))?|same in both eyes|(?:symptoms|chronic) (?:for|since) (?:\w+ ){{1,2}}(?:days|weeks|months|years))\W*", I)
_BACK_ELSE = re.compile(r"\bback (?:pain|surgery|hurts?|aches?|injury|spasms?|problems?)\b|\b(?:is|are|came|got|just) back from\b|\blost to follow[ -]?up\b", I)
_SOON = re.compile(r"^\W*(?:in )?(?:\d+|an?|one|two|three|four|five|six|eight|ten|twelve)(?: (?:to|or) \w+)? (?:days?|weeks?|months?)\b(?! (?:ago|old|after|of|post|history|now|out))", I)
_AHEAD = re.compile(r"\b(?:check\w*|recheck\w*|see|seen|call us|visit|back)\b.{0,120}\b(?:next (?:week|month|year)|(?:in|within) (?:\w+ ){1,2}(?:days?|weeks?|months?|years?))\b|\bhand(?:ing)? (?:her|him|them) over\b|\btransfer\w*|\btakes? over\b|\bfollows (?:her|him|them)\b|\buntil (?:january|february|march|april|may|june|july|august|september|october|november|december|spring|summer|fall|winter)\b", I)
# one eye named as the only one, or taken back; an eye that sees nothing
_ONLY_SIDE = re.compile(r"\b(?:just|only|really|wrong (?:eye|side)|not (?:in |on )?the (?:right|left)|about the (?:right|left)|(?:it|this|that)(?: is|'s) (?:in |on )?the (?:right|left))\b", I)
_NO_EYE = re.compile(r"\bprosthe\w+|\benucleat\w*|\beviscerat\w*|\bphthis\w*|\bartificial eye|\bglass eye|\bblind\b|\blost (?:the|her|his) (?:right|left)|\bno light perception|\bnlp\b", I)
_DENIED = re.compile(r"^\W*(?:no|denies|negative for|without)\b", I)
# words that the drug check does not take for a disease of the chart, and that are news about a kind of drug or a test all the same: this list only ever adds a question
_NEWS = [(k, re.compile(rf"\b(?:{v})", I)) for k, v in {
    "steroid": r"infiltrat|ulcer|infect|dendrit|herpe|hsv\b|zoster|shingles|fung|acanthamoeba|endophthalmitis|toxoplasm|syphil|tubercul|tb\b|steroids?\b|melt|epithelial defect|abrasion|glaucoma suspect|has glaucoma|(?:pressures?|iops?|tmax)\b.{0,30}\b(?:2[5-9]|[3-7]\d|high|elevated|up)\b",
    "prostaglandin drop": r"uveitis|iritis|macular edema|cme\b|herpe|pregnan|nursing\b|breast|prostaglandin",
    "beta blocker": r"pulse\b|asthma|copd|inhaler|wheez|oxygen\b|heart\b|faint|passed out|pacemaker|bradycard|beta[- ]?blocker|nursing\b|breast|yellow (?:cap|top)",
    "carbonic anhydrase inhibitor": r"sulfa|kidney|renal|dialysis|stones?\b|sickle|gutta|fuchs|endotheli|corneal? (?:is |looks |remains )?(?:edema|swollen|oedema)|pregnan|nursing\b|breast", "tetracycline": r"pregnan|nursing\b|breast|child|esophag|reflux", "alpha agonist": r"infant|toddler|baby\b(?! aspirin)|drowsy|nursing\b|breast",
    "anti-inflammatory (NSAID)": r"ulcer|melt|asthma", "miotic": r"detach|tears?\b|uveitis|iritis|narrow", "dilating drop": r"narrow|occludable|shallow|slit angle|plateau|angles?\b.{0,20}\b(?:closure|slit|barely|grade [01]|closed)\b|(?:has|have|needs?|wants?) to drive|drove", "antiviral": r"kidney|renal",
}.items()]
_LOW = re.compile(r"\b(?:light perception|hand motions?|count(?:ing)? fingers|nlp|lp|hm|cf)\b", I)
_CORRECTS = re.compile(r"\b(?:sorry|(?<!with )(?<!without )(?<!with best )correction|i mean|i meant|scratch|actually|no,)\b", I)

_CLASSES = {"steroid": {"corticosteroid"}, "prostaglandin drop": {"prostaglandin", "latanoprost"}, "beta blocker": {"beta blocker"}, "carbonic anhydrase inhibitor": {"carbonic drops", "carbonic tablets"}, "antiviral": {"acyclovir", "penciclovir", "ganciclovir"},
            "tetracycline": {"tetracycline"}, "antibiotic drop": {"fluoroquinolone", "aminoglycoside", "macrolide"}, "dilating drop": {"dilating"}, "anti-inflammatory (NSAID)": {"nsaid"}, "miotic": {"miotic"}}
_MEMBERS = {"antibiotic drop": {"polymyxin", "bacitracin", "trimethoprim", "vancomycin", "chloramphenicol"}, "antiviral": {"trifluridine"}, "dry eye drop": {"cyclosporine", "lifitegrast", "perfluorohexyloctane", "varenicline", "acoltremon"}, "allergy drop": {"olopatadine", "ketotifen", "azelastine", "epinastine", "bepotastine", "alcaftadine", "emedastine", "cetirizine", "cromolyn"},
            "alpha agonist": {"brimonidine", "apraclonidine"}, "rho kinase inhibitor": {"netarsudil"}, "antifungal": {"natamycin", "voriconazole", "amphotericin", "fluconazole"}}


@functools.lru_cache(512)
def kinds(name: str) -> frozenset:
    """What kind of drug this is: another one of the kind on the list, or named today, is news about it ("She is happy with Cequa." beside Restasis)."""
    got = cds.read(name).ingredients
    traits = {x for i in got for x in (*cds.DRUGS[i].families, *cds.DRUGS[i].risks)}
    out = {k for k, v in _CLASSES.items() if v & traits} | {k for k, v in _MEMBERS.items() if v & set(got)}
    return frozenset(out | ({"eye vitamins"} if re.search(r"\bareds|preservision|ocuvite|i-?caps|eye vitamins?|macuhealth", name, I) else set()))


def _stems(text: str) -> set[str]:
    return {re.sub(r"(?<=\w{4})e?s$", "", w) for w in sr.content(text)}


_COMMON = _stems(" ".join(_FILLER))


def heard(row: dict, sentences: list[str], but=()) -> str | None:
    """The sentence of today that speaks about the same thing. but: the marks of those that the physician has seen already."""
    what, side = row["list"], lambda s: False
    if what == "follow_up":
        hit = lambda s: not _BACK_ELSE.search(s) and (returns.named_visits(s) or re.search(returns._RETURN, s, I) or _SOON.search(s) or _AHEAD.search(s) or re.search(r"\b(?:her|him|them|patient) back\b|\bphone|\bmoves? (?:to|away)\b", s, I))      # noqa: E731
    elif what == "plan":
        words, mine = set(sr.content(row["text"])) - _FILLER, _stems(row["text"]) - _COMMON
        hit = lambda s: words and len(words & set(sr.content(s))) >= min(2, len(words)) or mine & _stems(s) and _AGAINST.search(s)      # noqa: E731
    elif what == "medications":
        words, mine = set(re.findall(r"[a-z]{5,}", row["name"].lower())) - _FILLER - _FORM, kinds(row["name"])
        hit = lambda s: (any(told._related(s[a:b], row["name"]) or kinds(s[a:b]) & mine for a, b, _ in own_words.drugs_said(s)) or words & set(re.findall(r"[a-z]{5,}", s.lower())) or "eye vitamins" in mine and "eye vitamins" in kinds(s)      # noqa: E731
                         or not _DENIED.match(s) and any(k in mine and v.search(s) for k, v in _NEWS))
    else:
        about, codes = {w for w in told._about(row["title"]) - _FILLER - _EXAM if w.isalpha()}, {w for w in sr.words(row["title"]) if re.fullmatch(r"[a-z]\d+[a-z]?", w)}
        hit = lambda s: told._things(s) & told._things(row["title"]) - {("test", "OCT")} or about & told._about(s) or codes & set(sr.words(s)) or re.search(r"\bfields?\b", row["title"], I) and _LOW.search(s)      # noqa: E731
    wide, eye = _ANY.get(what), row.get("eye")
    if eye in ("OD", "OS", "OU"):
        side = lambda s: sr.sides(s) and (sr.sides(s) != told._eyes(eye) and (_CORRECTS.search(s) or _ONLY_SIDE.search(s)) or sr.sides(s) & told._eyes(eye) and _NO_EYE.search(s))      # noqa: E731
    for s in sentences:
        if _mark(s) in but or _FINE.fullmatch(s) and not hit(s):
            continue
        if hit(s) or wide and wide.search(s) and _AGAINST.search(s) or _NOTHING_NOW.search(s) or side(s):
            return s
    return None


def _elsewhere(line: dict, s: str) -> bool:
    """Is this sentence surely about something else than this row: a plain finding, a complaint, a disease, a number? Else it stands beside the card."""
    if all(w in _EXAM for w in re.findall(r"[a-z]+", s.lower())) or _FINE.fullmatch(s):
        return True
    if line["list"] == "plan" and (_stems(line["text"]) - _COMMON) & _stems(s):
        return False
    return not told._clash(s, [line]) and (told._harmless(s, [line]) or (told._topic(s, [line]) or told._subject(s, [line])) and not told._speaks(s, [line]) and not told._BINDS.search(s))


_EXAM = said_findings.KNOWN | frozenset("""assessment both eye eyes right left od os ou the is are of in on with no and a an spk ac kp iop pachymetry punctum punctal discs disc fundus photophobia metamorphopsia glands capped quiet normal none first time open present absent trace plus mild moderate severe today patient has
    pain redness itching burning tearing discharge vision blurry corneal ulcer dry syndrome""".split())


def _like(line: dict, note: Note) -> str:
    if line["list"] == "medications":
        return "; ".join(label({"list": "medications", **m.model_dump()}) for m in note.medications if told._related(m.name, line["name"]))
    if line["list"] == "orders":
        return "; ".join(o.title for o in note.orders if told._alike(o, line)) or "an order or a visit"
    return (note.follow_up or "").strip(" .") or "a visit"


def spoken(masked: str, *typed: str | None, but=()) -> list[str]:
    """The sentences of today: dictated, and typed into the note (the physician's own plan lines are no news)."""
    out: list[str] = []
    for a, b in sr.sentences(masked):
        part = " ".join(masked[a:b].split())
        if out and re.search(r"\b(?:Dr|Mrs?|Ms|St)\.$", out[-1]):      # "Refer to Dr. Kim." is one sentence
            out[-1] += " " + part
        else:
            out.append(part)
    known = {_words(x) for x in [*out, *but]}      # dictated "Plan: warm compresses." and "Warm compresses" in the plan are one sentence
    for x in (" ".join(x.split()) for t in typed for x in told.plan_sentences(t)):
        if (k := _words(x)) and k not in known:
            known.add(k)
            out.append(x)
    return list(dict.fromkeys(out))


_WELL = re.compile(r"\b(?:clear|quiet|normal|flat|healthy|unremarkable|white|fine|good|no)\b", I)      # nothing to treat in the other eye


def _one_side(s: str) -> set[str]:
    """The one eye that this sentence is about, also "the left cornea"."""
    got = {"OD" if w.lower() in ("right", "od") else "OS" for w in re.findall(r"\b(?:right|left|od|os)\b", s, I)}
    return got if len(got) == 1 and not re.search(r"\bboth\b|\bou\b", s, I) else set()


def beside(rows: list[Row], name: str, eye: str | None, note: Note, masked: str, lists: dict, plan_words: str, dob, day, drafted=()) -> dict:
    """The card: which rows one press files, which are shown unticked because something was said today, and which are not offered, each with its reason."""
    from . import may_have      # late: it reads the letters, which read this
    out, off = [], []
    filed = [r["text"] for t in drafted or () if (r := told.own_row(t)) and r["list"] == "plan"]
    sentences = spoken(masked, note.assessment_text, note.plan_text, but=filed)
    words = "\n".join(x for x in (told.said(masked, drafted), note.assessment_text) if x)
    before = {a["id"] for a in drug_check.visit(lists, words, note.medications, [], None, [], plan_words, dob, day)}
    problems = [p["description"] for p in lists["problems"] if p.get("description")]
    unread = may_have._unread(lists, [{"name": m["name"], "lines": [], "until": None} for m in lists["medications"]])["medications"]
    for r in rows:
        line = r.line(eye)
        says = label(line)
        where = told.place([line], medications=note.medications, orders=note.orders, follow_up=note.follow_up, plan=note.plan_text)[0]
        why, tips, news = None, [], None
        if where == "there":
            why = "In this note already."
        elif where == "unsure" and r.list == "orders" and (same := [o for o in note.orders if told._alike(o, line)]) and all(told._things(o.title) != told._things(r.title) for o in same):
            news = f"In this note already: {_like(line, note)}."      # OCT of the nerve beside OCT of the macula: two scans
        elif where == "unsure":
            why = f"This note has something like it already: {_like(line, note)}."
        if r.list == "medications" and not why:
            listed = lambda ms: "; ".join(f"{m['name']}{told._EYES.get(m['eye'] or 'NA', '')} {m['sig'] or ''}".strip() for m in ms)      # noqa: E731
            if has := [m for m in lists["medications"] if told._related(m["name"], r.name)]:
                why = f"On the medication list already: {listed(has)}."
            else:
                kin = [m for m in lists["medications"] if kinds(m["name"]) & kinds(r.name)]
                drafted_kin = [m for m in note.medications if kinds(m.name) & kinds(r.name)]
                fresh = [a for a in drug_check.visit(lists, words, [*note.medications, scribe.MedDraft(name=r.name, eye=line["eye"], sig=r.sig)], [], None, [], plan_words, dob, day) if a["id"] not in before]
                why = " ".join(a["message"] for a in fresh if a["severity"] == "stop") or None
                tips = [a["message"] for a in fresh if a["severity"] != "stop"]
                news = (f"On the medication list, of the same kind: {listed(kin)}." if kin else f"In this note, of the same kind: {', '.join(m.name for m in drafted_kin)}." if drafted_kin
                        else f"This line of the medication list cannot be read, so nobody knows whether it is the same drug: {'; '.join(unread)}." if unread else next((t for t in tips if not re.search(r"(?i)^not checked|: checked for allergies only", t)), None))
        if why:
            off.append({"label": says, "why": why})
            continue
        quote = heard(line, sentences) or heard(line, problems)
        tips = [t for t in ([] if news in tips else [news] if news else []) if t] + tips
        out.append({"row": line, "label": says, "tick": not quote and not news, "said": quote, "tips": tips})
    said = [r["said"] for r in out if r["said"]]
    other = {"OD": {"OS"}, "OS": {"OD"}}.get(eye) if any(r["row"].get("eye") == eye for r in out) else None
    also = [s for s in sentences if not any(s in q for q in said) and (any(heard(r["row"], [s]) or not _elsewhere(r["row"], s) for r in out) or other and _one_side(s) == other and not _WELL.search(s))]
    also = [s for s in also if s in set(sorted(also, key=lambda s: not (_AGAINST.search(s) or _CORRECTS.search(s)))[:6])]
    out = [{**r, "told": token(r["row"], *[*dict.fromkeys(said), *also][:SHOWN])} for r in out]
    return {"name": name, "eyed": any(r.eyed for r in rows), "eye": eye, "rows": out, "out": off, "also": also}


# ---------- before signing ----------
def contradicted(entries: list[str], stands, masked: str, *typed: str | None) -> dict | None:
    """What was said today that may change a filed row and did not stand on the card when it was pressed: "Start timolol left eye." after the plan filed it for the right one,
    "The right eye is prosthetic.". One question, whatever it holds: the sentences, and the rows they may be about.
    stands: is this row still in the note?"""
    every = [(set(told._own(t)[0].split()), r) for t in dict.fromkeys(entries or ()) if (r := told.own_row(t))]
    lines = [(seen, r) for seen, r in every if stands(r)]
    sentences = spoken(masked, *typed, but=[r["text"] for _, r in lines if r["list"] == "plan"]) if lines else []

    def touched(s: str) -> list[dict]:
        """"Skip the Restasis." is about the Restasis alone, also when that line has been taken out since."""
        surely = [r for _, r in every if heard(r, [s])]
        return [r for seen, r in lines if _mark(s) not in seen and (r in surely if surely else not _elsewhere(r, s))]
    found = [(s, rows) for s in sentences if (rows := touched(s))]
    if not found:
        return None
    about = [r for _, r in lines if any(r in rows for _, rows in found)]
    return {"rows": about, "said": [s for s, _ in found],
            "message": f"Said today and not seen beside your own plan: {' '.join(f'“{s[:300]}”' for s, _ in found)} In the note from that plan: {'; '.join(map(label, about))}. Does it still stand?"}
