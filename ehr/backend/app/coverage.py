"""What the physician SAID that the draft does not hold: prescriptions, orders, procedures, the return visit, abnormal findings.

Why: every other check starts from a fact in the draft and asks whether the words support it. A fact the extractor dropped
leaves nothing to check, so "Continue Preservision twice a day" could vanish and the screen still said "Ready to sign".
This check starts from the words instead. It does not depend on which extractor made the draft.

Rules:
- Pure and deterministic, no clinical thresholds. It never fills anything in: it shows the words and the physician decides.
- Physician speech only (an unlabelled dictation is the physician's). Questions, "if ..." sentences, history, refusals and
  words taken back later are not instructions and stay silent.
- When unsure it asks. A false alarm costs the physician one click, silence costs the patient the drug: so a word such as "risk",
  "allergy" or "resolved" silences only the drug or finding it directly governs, never the rest of the clause.
- An omission is BLOCKING (kind "uncertain", code CODE), because a lost prescription or return visit is lost care. Filing the
  missing thing clears it (signing.review_submission); otherwise the physician confirms it was left out on purpose.
- It is pattern matching over known wording, so silence is NOT proof that nothing was dropped.
"""
import datetime as dt
import difflib
import re
from functools import lru_cache

from . import own_words, paper_words, redness, returns, scribe_review as sr
from .ambient import lexicon as L

CODE = "not_in_draft"
I = re.I

LABEL = re.compile(r"^(physician|patient|technician|nurse|family|interpreter|other|unknown):\s*", I)
CONDITION = re.compile(r"\b(if|unless|might|may|could|would(?! like)|(?<!\bi )would|consider|in case|whether)\b", I)
QUESTION = re.compile(r"(?<!okay)(?<!\bok)(?<!all right)(?<!alright)(?<!sound good)\?\s*$", I)      # "Start timolol, okay?" is an instruction
REFUSED = re.compile(r"\b(no|not|won'?t|don'?t|didn'?t|never|without|instead of|declin\w+|hold off|defer\w*)\b", I)
PAST = re.compile(r"\b(history of|h/o|s/p|status post|previous(?:ly)?|prior|last (?:visit|time|year|week|month)|ago|back in (?:19|20|twenty)|used to|"
                  r"had been|was (?:started|given|prescribed))\b", I)
LONG_AGO = re.compile(r"^\W*(?:[\w-]+ ){0,3}(?:ago|last (?:visit|time|year|week|month)|previously)\s*,", I)      # "Two years ago, she had laser, ..."
# Today's visit described as a return visit. The match takes the visit words with it; what is left may still name the next one.
HERE_FOR = re.compile(r"\b(?:(?:here(?: today)? for|this is|presents? for|comes in for) (?:[\w-]+ ){0,4}?(?:follow[- ]?up|visit|appointment|re-?check)(?!\s+(?:in|at)\b)|(?:came|been) back)\b", I)
# Someone else's instruction, or what a person already does: talk about a drug that is not an instruction given now.
NOT_MINE = re.compile(r"\b(?:(?:was|were|been) told|told (?:me|us)|(?:other|another) (?:doctor|physician|provider)|"
                      r"(?:doctor|dr\.?) [a-z]+ (?:\w+ )?(?:want\w*|start\w*|told|gave|put|has)|"
                      r"(?:your|her|his|their) (?:brother|sister|mother|father|mom|dad|wife|husband|son|daughter|aunt|uncle|friend)\s+(?:needs?|uses|takes|starts|started|is|has|was)|"
                      r"(?:patient|she|he|they|you) (?:is |are )?(?:still|already|currently|continues to)(?! (?:need|should|must|have to)))\b", I)
ALLERGIC_TO = re.compile(r"\b(?:allerg(?:y|ic|ies)(?: reaction)?|intoleran(?:t|ce)) (?:to|of) (?:the )?$", I)      # right before the drug
THE_SAME = re.compile(r"\b(it|them|that|those|both)\b", I)
AGAIN = re.compile(r"\b(repeat|redo|order|schedule|get (?:it|them|one|another)|do (?:it|them) again)\b", I)      # "the OCT looks stable, repeat it in a year"
GO_AHEAD = re.compile(r"\b(proceed|go ahead|scheduled?|performed|injected|given|do (?:it|this|that)|did (?:it|this|that)|wants? (?:it|to))\b", I)      # consent talk, then the act
KEEP_ON = re.compile(r"\b(?:don'?t|do not|never|not) (?:stop|discontinue|forget|skip|miss|change)\b", I)      # "don't stop the latanoprost" asks for it
NOT_THAT_ONE = re.compile(r"\b(?:rather than|instead of|in place of) (?:(?:the|her|his|your) )?$", I)      # "stop brimonidine rather than timolol": the timolol stays
TAKEN_BACK = re.compile(r"\b(scratch that|never mind|forget (?:that|it))\b", I)
BECAUSE = re.compile(r"\b(?:so|because|therefore|and (?=(?:will|we|i|i'll|we'll|you|there|it|she|he|start|continue|resume|restart|add|come|follow|see)\b))", I)      # "the pressure is not controlled so start timolol": the "not" is not about timolol

DIRECTIVE = re.compile(r"\b(start|begin|prescribe|continue|resume|restart|add|increase|decrease|taper|switch(?: \w+)? to|change to|stay on|"
                       r"keep(?: (?:using|taking|on|up))?|use|take|stop|discontinue)\b\s+"
                       r"(?:(?:the|your|his|her|their|with|using|taking|on|oral|topical|some|a|an)\s+)*(?P<what>[a-z][a-z-]{3,})", I)
STOPS = re.compile(r"\b(stop|discontinue|hold|come off)\b", I)
MED_CUE = re.compile(r"\b(put (?:you|her|him|them) on|give (?:you|her|him|them)|go with|hold|start|begin|prescrib\w*|continue|resume|restart|add|increase|decrease|taper|switch|change|stay on|keep|use|take|stop|discontinue|go (?:up |down |back )?to (?=once|twice|three|four|every))\b", I)

GIVES_IT = re.compile(r"\b(?:(?:re)?start|begin|prescrib\w*|resume|add|switch|change|put (?:you|her|him|them) on|give (?:you|her|him|them)|go with|use|cover with|replace|start(?:ed)? (?:her|him|them) on|treat with|try(?! to\b)|trial of|samples? of)\b", I)      # without a schedule "Continue aspirin" is no news
PLAN_HEAD = re.compile(r"^\s*(?:the )?plan\b\s*(?:is|:|,)", I)
NO_DRUG = re.compile(r"(patch|warm|lid|wear|that|this|them|these|those|drops?$|using|taking|time$|amsler|care$|caution)", I)

ORDER_CUE = re.compile(L.ORDER_CUE.pattern + r"|^\s*(?:the )?plan\b\s*(?:is|:|,)?|\b(?:please get|get)\b|\brecommend\w*\b", I)
ORDERS = [("oct", r"oct\b|optical coherence"), ("visual field", r"visual fields?|field test"), ("fundus photo", r"fundus photo\w*"),
          ("fluorescein angiogram", r"fluorescein|angiogra\w*"), ("topography", r"topograph\w*"), ("b-scan", r"b-?scan"),
          ("gonioscopy", r"gonioscopy"), ("pachymetry", r"pachymetry"), ("biometry", r"biometry"), ("a1c", r"a1c"), ("mri", r"mri"),
          ("ct scan", r"ct scan"), ("carotid", r"carotid"), ("biopsy", r"biopsy"), ("blood tests", r"blood (?:work|tests?)|labs?\b|esr|crp")]
ORDER_RX = [(n, re.compile(rf"\b(?:{p})", I)) for n, p in ORDERS]
# The test is talked about, not asked for: words right before it, or right after it.
SEEN = re.compile(r"\b(?:did|had|reviewed|let me (?:see|pull|look)\b.*) (?:\w+ ){0,3}$", I)
SHOWED = re.compile(r"^\w*\s+(?:(?:of|from) (?:\w+ ){1,4}|\w+ )?(?:(?P<said>showed|shows)|looks?|came back|(?:is|are|was|were) (?:back|stable|normal|fine|done)|done)\b", I)
ON_SCREEN = re.compile(r"\blet me\b.*\bon the screen\b", I)
# "Plan: A1c is nine, message to her primary care doctor.": the whole sentence is a result and who hears of it, nothing is asked for
A1C_RESULT = re.compile(r"\W*(?:(?:the )?plan\W+)?(?:(?:her|his|the|last|latest) )*(?:hemoglobin )?a1c (?:is|was|of) (?:\d+(?:\.\d+)?|(?:five|six|seven|eight|nine|ten|eleven|twelve)(?: point [a-z]+)?)(?: percent|%)?"
                        r"(?:, (?:(?:a )?(?:message|letter|note) to|we'?ll let) (?:the |her |his |their )?(?:primary(?: care)?|pcp|family)(?: (?:doctor|physician|provider))?(?: know)?)?\W*", I)
A1C_AGAIN = re.compile(r"\b(?:it|one|another|again|repeat|re-?check|new|order|check|over-?due|due|a1c|labs?|blood ?work|update)\b", I)
REFERRAL = re.compile(L.REFERRAL.pattern + rf"|\breferring (?:you|her|him|them)\b|{sr.ASK_CONSULT}", I)

RETURN = re.compile(r"\b(follow[- ]?up|come back|back (?:in|tomorrow|next)|see (?:me|us|you|her|him|them|patient)|return|re-?check|check (?:\w+ ){0,3}again|rtc|"
                    r"(?:next|pre-?op|post-?op) (?:visit|appointment)|appointment)\b", I)
SOON = re.compile(r"\b(tomorrow|next (?:week|month|year)|(?:a )?(?:couple|few)(?: of)? (?:days|weeks|months))\b", I)

# Findings that change care. The first word group is also what must appear in the note for the finding to count as filed.
LESIONS = [("edema", r"o?edema"), ("hemorrhage", r"ha?emorrhages?"), ("fluid", r"(?:sub|intra)retinal fluid|fluid (?:under|in|beneath) the (?:retina|macula)"),
           ("retinal tear", r"(?:retinal|flap|horseshoe) tears?|tear in the retina"), ("detachment", r"(?<!vitreous )detachments?|detached retina|retina (?:is |has |looks )?detached"),
           ("hypopyon", r"hypopyon"), ("hyphema", r"hyphema"), ("infiltrate", r"infiltrates?"), ("dendrite", r"dendrit\w+"),
           ("ulcer", r"ulcers?|ulceration"), ("epithelial defect", r"epithelial defect"),
           ("neovascularization", r"neovascular\w*|new vessels"), ("macular hole", r"macular hole")]
ABSENT_BEFORE = re.compile(r"\b(?:negative for|rul(?:ed|es|ing) out|den(?:y|ies|ied)|free of)\b(?!.*\b(?:is|are|has|have|shows?|there)\b)", I)
ABSENT_AFTER = re.compile(r"^\s*(?:has |have |is |are |was |were )?(?:now |all |completely |fully )?(?:resolved|gone)\W*$", I)
STILL_THERE = re.compile(r"\b(?:not|never) (?:\w+ )?(?:resolved|gone|cleared|improved)\b", I)
# Teaching about what could happen: silences what comes after it in the clause, up to a verb that says something was done or is there.
# It ends where the sentence turns to what is there: "risk of vision loss WITH this macular hole", "risk of blindness from THE detachment".
COUNSEL = re.compile(r"\b(?:risks?(?:(?: and|,)? benefits)? (?:of|for|including|such as)|(?:return )?precautions? (?:for|including)|warning signs? (?:of|for)|"
                     r"(?:watch|look)(?: out)? for)\b(?!.*\b(?:injected|performed|did|there is|there are|has|have|with|from|after|(?:of|in) (?:the|this|your))\b)", I)
COMPLICATIONS = {"detachment", "hemorrhage"}      # what consent talk names; "precautions for the hyphema" is about a hyphema that is there
SPEAKS = re.compile(r"\b(injected|performed|done|od|os|ou|eyes?|is|are|was|has|have|shows?|we|i|there|will|today)\b", I)      # a clause of its own, not one more word of a list
# an instruction next to a finding that nothing else asks about: "disc edema left eye, MRI brain and orbits". The question that quotes the whole sentence stays
CARE_BESIDE = re.compile(r"\b(?:mri|ct|b.?scan|ultrasound|inject|laser|tap|paracentesis|sutures?|bandage|saline|start|stop|continue|resume|refer|cultures?|cultured|vitrectomy|patch|admit|blepharitis)\b", I)
LESION_RX = [(n, re.compile(rf"\b(?:{p})\b", I)) for n, p in LESIONS]


@lru_cache(4096)
def _named(clause: str) -> tuple[frozenset, tuple]:
    """(the tests, the lesions) a clause names. It depends on the clause alone, and the note is reviewed after every edit: looked up once."""
    return frozenset(n for n, rx in ORDER_RX if rx.search(clause)), tuple((n, rx) for n, rx in LESION_RX if rx.search(clause))


def physician_words(transcript: str) -> str:
    """The transcript without lines labelled as someone else's speech, labels removed. Unlabelled text is kept whole."""
    keep = []
    for line in transcript.split("\n"):
        m = LABEL.match(line)
        if not m:
            keep.append(line)
        elif m.group(1).lower() in ("physician", "unknown"):
            keep.append(line[m.end():])
    return "\n".join(keep)


def _med_rx(word: str):
    """(name, pattern that recognises the drug under any of its known names)"""
    for name, rx in L.MED_RE:
        if rx.search(word):
            return name, rx
    return word.lower(), re.compile(rf"\b{re.escape(word)}\b", I)


# When the screen may offer "Prescribe timolol, left eye" for a lost drug: a known drug, and every word of its sentence is one of
# these, the drug or its strength. Anything else ("avoid", "holding", "if", "the other eye", a second drug) is only offered as plan
# words. Text alone cannot prove the instruction stood until the end of the visit: the button names drug and eye, the physician decides.
RX_VERB = re.compile(r"\b(?:start|begin|prescribe|continue|resume|restart)\b", I)
RX_WORDS = set("""plan please let's lets we'll i'll we i will go ahead and to you her him them on the your his their with
    start begin prescribe continue resume restart drop drops ointment gel tablet tablets acetate one two three four once twice time times
    a an per day daily every hour hours at bedtime night nightly morning evening in left right both each eye eyes od os ou as needed
    1 2 3 4 today bid tid qid qhs prn percent""".split())


TAKES_BACK = re.compile(r"\b(?:hold|skip|cancel|change|oops|apolog\w*|should be|let'?s use|declin\w*|refus\w*|stop|instead|replace|wrong|second thought|allerg\w*|asthma|(?:use|put|do|make|start) (?:it|that)|not)\b", I)


def _plain_rx(name: str, rx, sent: str, after: str, text: str) -> bool:
    if rx not in [r for _, r in L.MED_RE] or re.search(r"ointment|acetate", name) and re.search(r"\b(?:tablets?|mg)\b", sent, I):      # "erythromycin 500 mg" is not the ointment
        return False
    left = re.sub(r"\b\d+(?:\.\d+)?\s?(?:%|mg\b)|\bfor \w+ (?:days?|weeks?|months?)\b", " ", rx.sub(" ", sent), flags=I)
    if not (len(rx.findall(text)) == 1 and RX_VERB.search(sent) and set(re.findall(r"[a-z0-9']+", left.lower())) <= RX_WORDS):
        return False
    near = text[text.find(sent) + len(sent):]
    near = near[:next((e for _, e in list(sr.sentences(near))[1:2]), len(near))]      # the next two sentences
    return (not sr.CORRECTION.search(sent) and not sr.TAKEN_BACK.search(text) and not sr.CORRECTION.search(near) and not TAKES_BACK.search(near)
            and not ONLY_EYES.search(after) and not re.match(r"\W*(?:no|but|only|unless|if|when|once)\b", after, I))


def parts(sentence: str) -> list[str]:
    """Clauses, also cut at "so" / "because": a "not" or "previous" in one of them says nothing about the others."""
    return list(_parts(sentence))


@lru_cache(1024)
def _parts(sentence: str) -> tuple[str, ...]:      # kept: a dictation is reviewed again after every change of its note
    return tuple(p for a, b in sr.clauses(sentence) for p in BECAUSE.split(sentence[a:b]) if p.strip())


def taught(clauses: list[str], k: int, at: int) -> bool:
    """Is the word at this place of clause k part of teaching, or of its list ("watch for flashes, floaters, or a detachment")?"""
    if COUNSEL.search(clauses[k][:at]):
        return True
    while k and not SPEAKS.search(clauses[k]):
        k -= 1
        if COUNSEL.search(clauses[k]):
            return True
    return False


def reported(clause: str, m) -> bool:
    """Is the test in this clause a result or a picture being looked at? A clause that orders it first ("get an OCT to see how the
    fluid looks") is an order."""
    after = SHOWED.match(clause[m.end():])
    if after and after["said"] or ON_SCREEN.search(clause):
        return True
    return bool((after or SEEN.search(clause[:m.start()])) and not ORDER_CUE.search(clause[:m.start()]))


def instructs(sentence: str, quote: str) -> bool:
    """Do these words of the physician tell the patient what to do from now on? Used before a provider's label is changed to an
    instruction (ambient/claude.py): the clause around the quote decides, because a quote can leave out the "do not"."""
    if QUESTION.search(sentence) or LONG_AGO.search(sentence):
        return False
    around = [p for p in parts(sentence) if p.strip().lower() in quote.lower() or quote.strip(" .").lower() in p.lower()] or [sentence]
    return not any((REFUSED.search(p) and not KEEP_ON.search(p)) or PAST.search(p) or CONDITION.search(p) or NOT_MINE.search(p)
                   or HERE_FOR.search(p) and not RETURN.search(HERE_FOR.sub(" ", p)) for p in around)


@lru_cache(4096)
def _taken_back(sentence: str, after: str) -> bool:
    """Does the next sentence withdraw this one? "Sorry, let me move the chair" and "Actually, make that six times a day" do not:
    the instruction stands (its new eye or frequency is the business of the other checks)."""
    m = sr.CORRECTION.search(after)
    if not m or len(sr.words(after[:m.start()])) >= 2:
        return False
    rest = after[m.end():]
    named = [rx for _, rx in [*L.MED_RE, *ORDER_RX, *L.PROC_RE, *LESION_RX]]
    return bool(not sr.words(rest) or TAKEN_BACK.search(after)
                or REFUSED.search(rest) and (len(sr.words(rest)) <= 2 or re.search(r"\b(it|that|those|them|start|do)\b", rest, I)) or any(rx.search(rest) for rx in named)
                or _new_interval(sentence, after))


def _new_interval(sentence: str, after: str) -> bool:
    """"Come back in 2 weeks. Sorry, 8 weeks.": the next sentence opens with a correction and names another interval."""
    m = sr.CORRECTION.search(after)
    return bool(m and len(sr.words(after[:m.start()])) < 2 and RETURN.search(sentence) and sr.intervals(after[m.end():]))


def _apart(a: str, b: str) -> bool:
    """Two pieces of speech about different eyes."""
    x, y = sr.sides(a), sr.sides(b)
    return bool(x and y and not x & y)


def _services(words: str) -> set[str]:
    """The colleagues a sentence sends the patient to: "Refer to cornea" and "order a retina consult" are two referrals."""
    return {(m[1] or m[2] or m[3]).lower().removeprefix("vitreo")[:5] for m in sr.SENT_TO.finditer(words)}


MORE_EYES = re.compile(r"\W*(?:(?:and|or|plus|then)\b\W*)?(?:also )?(?:(?:in|of|for) )?(?:the )?(?:od|os|left(?: eye)?|right(?: eye)?)\b"
                       r"(?=\W*$|\W*(?:in|on|at|next|today|now|too|before|again|for|as)\b)", I)


ONLY_EYES = re.compile(r"^\W*(?:(?:also|and|plus|actually|sorry|do|same|for|the|in|on|of|too|as|well|let'?s|make|it|get|please|both|left|right|eyes?|od|os|ou)\b\W*)+$", I)
# an eye named only to say why or against what, not where to test
WHY = re.compile(r"\b(?:to compare|compared?|s?he left|before (?:\w+ ){0,3}(?:surgery|injection|laser))\b.*$", I | re.S)
DILATE = re.compile(r"\bdilat\w+ (?:of )?(?:both|the (?:left|right)|od|os|ou)(?: eyes?)?\b", I)      # "OCT right eye, then dilate both eyes"
# "Sorry, the right eye is the one with the cataract": a remark about the eye, not a change of the order
REMARK = re.compile(r"\b(?:fine|pressure|vision|is the one|looks?)\b", I)
EYE_WORDS = {"OD": "for the right eye", "OS": "for the left eye"}


def _whole_request(clause: str, main: str) -> str:
    """The clause with what the splitter cut off when it still speaks of eyes: "Order OCT OD" + "and OS", or a spoken correction."""
    rest = main[max(main.find(clause), 0):]
    if not sr.sides(clause) or sr.CORRECTION.search(rest):
        return rest
    more = MORE_EYES.match(rest[len(clause):])
    return clause + more.group(0) if more else clause


def _eye_lost(rx, words: str, after: str, orders, typed=()) -> tuple[str, bool]:
    """(the eye that is missing in words or "", whether the next sentence said it). Asked for in an eye that no order of this kind holds ("Order OCT OD. Order OCT OS." filed for OD only). An order for both
    eyes, or one without an eye (asked about elsewhere), covers it. "Right eye, sorry, left eye" and "Actually, make it OS" in the
    next sentence (after) mean the last eye."""
    eyes = {o.eye for o in orders if rx.search(o.title)}
    if eyes:
        eyes |= set().union(*(sr.sides(t) for t in typed if rx.search(t)))       # words the physician typed into the plan count too
    asked = sr.sides(DILATE.sub(" ", WHY.sub("", words)))
    for m in sr.CORRECTION.finditer(words):
        asked = sr.sides(words[m.end():]) or asked
    here, changed = asked, sr.CORRECTION.search(after)
    if ONLY_EYES.search(after) and (sr.ALSO.search(after) or not changed):      # "Also OS.", "And the left eye."
        asked = asked | sr.sides(after)
    elif changed and not sr.ALSO.search(after) and not sr.RESULT.search(after) and not REMARK.search(after):
        asked = sr.sides(after[changed.end():]) or asked                          # "Actually, make it OS.", "Actually, do both eyes."
    lost = asked - eyes
    if not eyes or not eyes <= {"OD", "OS"} or not lost:
        return "", False
    return " and ".join(EYE_WORDS[e] for e in sorted(lost)), asked != here


@lru_cache(4096)
def _later(words: str) -> bool:
    """A test asked for at a later date, not today."""
    return bool(sr.intervals(words) or re.search(r"\bnext (?:visit|time|week|month|year)\b", words, I)) and not sr.NOW.search(words)


def _visits(words: str) -> list[int]:
    """The return visits these words name, in days; "tomorrow" is one."""
    soon = returns.next_day_return(words, dt.date(2000, 1, 1))
    words = returns.settled(HERE_FOR.sub(" ", words))
    return [*returns.named_visits(words), *([(soon - dt.date(2000, 1, 1)).days] if soon else [])]


def _two_visits(a: str, b: str) -> bool:
    """"Return in 1 week for pressure. ... Come back in 6 months.": the earlier one stands too, unless the later one opens with a correction or
    names every visit of the earlier. After a mere "Dilated exam in 6 months." an earlier return stands even when its words name no clear visit."""
    x, y, m = _visits(a), _visits(b), sr.CORRECTION.search(b)
    if not RETURN.search(HERE_FOR.sub(" ", b)):
        x = x or returns.all_days(a)
    return bool(y) and not (m and len(sr.words(b[:m.start()])) < 2) and any(not any(returns.same_visit(i, j) for j in y) for i in x)


NEW_ONE = re.compile(r"\b(?:every (?:morning|night|evening)|b\.?i\.?d|instead|new|trial|samples?|taper)\b", I)      # beside FREQ: this drug is being given


def _added(draft: str, plan: str) -> str:
    """The words the plan has and the draft's plan had not. Correcting one misheard word must not make the whole plan the physician's own."""
    old, new = ([(w.strip(".,;:").lower(), w) for w in x.split()] for x in (draft, plan))
    ops = difflib.SequenceMatcher(None, [w for w, _ in old], [w for w, _ in new], autojunk=False).get_opcodes() if draft != plan else []
    return " ; ".join(" ".join(w for _, w in new[c:d]) for op, _, _, c, d in ops if op in ("insert", "replace"))


def _filed(result, medications, orders, billing, follow_up, findings) -> dict[str, str]:
    """Where each kind of thing counts as filed. The draft's own plan text is not enough for a prescription or an order: one
    fact's quote ("start A and B") can carry the words of another fact that was lost. Words the PHYSICIAN added to the plan are."""
    lines = [*billing.procedures, *billing.diagnostics]
    f = {k: v for k, v in findings.model_dump().items() if v}
    done = " ; ".join(c.description for c in lines)
    typed = _added(result.findings.plan_text or "", f.get("plan_text", ""))
    return {"meds": " ; ".join([*(m.name for m in medications), typed]), "plan": f"{f.get('plan_text', '')} ; {follow_up or ''}",
            "orders": " ; ".join([*(o.title for o in orders), done, typed]), "follow_up": follow_up or "",
            "next": " ; ".join([*(o.title for o in orders), typed, follow_up or ""])}


def _finding_filed(rx, eyes: set, findings) -> bool:
    """The note states this abnormality, not denied, for an eye the physician named (any field when no eye was named)."""
    for k, v in findings.model_dump().items():
        for c in parts(str(v)) if v else ():
            own = {sr.eye_of(k)} if sr.eye_of(k) else sr.sides(c)
            if rx.search(c) and not sr.NEGATED.search(c) and not ABSENT_BEFORE.search(c) and (not eyes or not own or own & eyes):
                return True
    return False


def unfiled(result, transcript: str, *, medications=None, orders=None, billing=None, follow_up=..., findings=None, flagged=()) -> list[sr.Item]:
    """(kind, field, message) for every instruction or abnormal finding the physician spoke that the note does not hold.
    The keyword arguments replace the draft's own lists with the ones being signed. flagged: messages already asking the
    physician about something (a blocking item that names it is enough; it is not asked twice)."""
    from . import coverage_more, left_out, normal_exam, said_findings, same_again, test_results, unchanged           # here, not at the top: they read this module's word lists
    findings = findings or result.findings
    medications = result.medications if medications is None else medications
    orders = result.orders if orders is None else orders
    filed = _filed(result, medications, orders, billing or result.billing, result.follow_up if follow_up is ... else follow_up, findings)
    typed = filed["orders"].split(" ; ")[len(orders):]
    text = physician_words(transcript)
    spoken = {v for _, v in sr.intervals(text)}
    asked = " ; ".join(flagged)
    apart = unchanged.exceptions(text, findings)            # "unchanged except ...": asked about there
    unheld = [q for q in said_findings.lost(text, findings) if not unchanged.is_claim(text, q) and not any(q in x for x in apart)]      # what the exam question quotes, with the structure and the eye
    out: dict[str, list[tuple[bool, str, str]]] = {}      # field -> [(is it missing?, what, words)]

    def heard(field, missing, what, words):
        """A later sentence replaces an earlier one, unless they are two things: different eyes, or a test today and one to repeat."""
        words = " ".join(words.split())
        out[field] = [x for x in out.get(field, []) if (_two_visits(x[2], words) if field == "follow_up" else _apart(x[2], words) or field == "orders[referral]" and not _services(x[2]) & _services(words) and _services(x[2])
                       or field.startswith("orders") and _later(x[2]) != _later(words))] + [(missing, what, words)]

    def treated(field, rx, sent):
        """heard() for a treatment: one given today is asked about by its own sentence, whatever is said later about the next one."""
        words, today, keep, joins = " ".join(sent.split()), coverage_more.given(sent, rx), [], True
        for x in out.get(field, []):
            stays, too = (True, True) if _apart(x[2], words) else coverage_more.beside(x[2], words, rx)
            keep, joins = keep + [x] * stays, joins and too
        have = coverage_more.on_the_note(rx, sent, orders, " ; ".join(typed)) if today else rx.search(filed["orders"])
        known = " ; ".join(m for m in flagged if not (today and m.startswith('order "'))) if today else asked      # a question about the next one is not about this one
        out[field] = keep + [(not have and not rx.search(known), "a procedure", words)] * joins

    def refused(field, clause):
        out[field] = [x for x in out.get(field, []) if _apart(x[2], clause)]      # "not in the left eye" leaves the right eye's alone

    def back_again(main, words):
        """The return visits this sentence names: is each of them one that signing puts on the front desk's list?"""
        said = {v for _, v in sr.intervals(main)}
        mine = {v for _, v in sr.intervals(filed["follow_up"])}
        visits, booked = _visits(words), [*returns.return_days(filed["follow_up"], findings.plan_text), *returns.all_days(filed["orders"])]
        held = all(any(returns.same_visit(v, b) for b in booked) for v in visits) if visits else \
            not said or bool(said & {v for _, v in sr.intervals(filed["plan"] + " ; " + filed["orders"])})
        # an interval nobody dictated is already a blocking item of its own (scribe_review.check_follow_up): not asked twice
        have = bool(filed["follow_up"].strip()) and (held or bool(mine) and not mine & spoken)
        heard("follow_up", not have and "follow_up" not in asked, "a return visit", words)

    spans = [text[s:e] for s, e in sr.sentences(text)]
    for i, sent in enumerate(spans):
        if QUESTION.search(sent):
            continue
        # "Come back in 2 weeks. Actually, 8 weeks.": still a return visit, at the last interval; what else the sentence says stands too
        both = f"{sent} {spans[i + 1]}" if i + 1 < len(spans) else ""
        moved = bool(both and returns.named_visits(both) and (returns.corrected(both) and not returns.corrected(sent) or _new_interval(sent, spans[i + 1])))
        if moved and not (returns.corrected(both) or filed["follow_up"].strip()):
            heard("follow_up", "follow_up" not in asked, "a return visit", both)       # which visit the new interval belongs to is the physician's to say
        elif moved and returns.corrected(both) and not sr.check_follow_up(filed["follow_up"], transcript):
            back_again(both, both)
        elif moved:
            pass
        elif both and _taken_back(sent, spans[i + 1]):
            continue
        after = spans[i + 1] if i + 1 < len(spans) else ""
        if m := sr.JUST_THAT.fullmatch(sent):                # "No visual field, just the OCT.": the OCT is wanted
            want = m["a"] or m["b"]
            rx = next((rx for _, rx in ORDER_RX if rx.search(want)), None) or re.compile(re.escape(want.split()[0].rstrip("s")), I)
            heard(f"orders[{next((n for n, x in ORDER_RX if x is rx), want.lower())}]", not rx.search(filed["orders"]) and not rx.search(asked), "an order", sent)
            continue
        cond = CONDITION.search(sent)
        main = sent[:cond.start()] if cond else sent       # "Come back in a month, sooner if it hurts": the part before "if" stands
        live = parts(main)
        if LONG_AGO.search(main):
            live = live[2:]                                # "Two years ago, she had laser, now there is ...": the third clause is about today
        if not live:
            continue
        # --- medications: a known drug under an instruction, or an instruction with a dosing frequency ("... twice a day")
        names = {}
        opens = sr.CORRECTION.search(main)              # "Sorry, brimonidine twice a day.": the new drug, with no verb of its own
        if MED_CUE.search(main) or (PLAN_HEAD.search(main) or opens and not sr.words(main[:opens.start()])) and sr.FREQ.search(main):
            names = {n: rx for n, rx in L.MED_RE if rx.search(main)} if L.ANY_MED.search(main) else {}
            m = DIRECTIVE.search(main)
            if m and not names and sr.FREQ.search(main) and not NO_DRUG.match(m["what"]):
                names = dict([_med_rx(m["what"])])
        if GIVES_IT.search(main) or MED_CUE.search(main) and sr.FREQ.search(main):       # the drugs this module's list lacks, and those no list holds ("Restart Alrex in the right eye")
            for a, b, n in own_words.drugs_said(main):
                if not any(rx.search(main[a:b]) for rx in names.values()) and not own_words.NO_BOTTLE.search(main) and own_words.to_use(n, " ".join(main.split())):
                    names[n] = own_words.by_name(n)
        for n, rx in names.items():
            # "your other doctor started timolol" is not an instruction; "start the timolol your other doctor stopped" is
            says = [(k, m) for k, c in enumerate(live) for m in rx.finditer(c)]
            allergy = [k for k, m in says if ALLERGIC_TO.search(live[k][:m.start()])]
            mine = [live[k] for k, m in says if k not in allergy and not PAST.search(live[k]) and (not NOT_MINE.search(live[k][:m.end()])
                    or MED_CUE.search(live[k][m.end():]) and THE_SAME.search(live[k][m.end():]))]          # "... already using X will continue it"
            mine += [live[k] for k, m in says if k in allergy and not ALLERGIC_TO.search(live[k][:m.start()])]      # "... allergy to X stop X"
            if not mine:                                   # "you are still using the latanoprost, keep taking it"; "... X and Y, continue both"
                # after an allergy only "stop using it" is about the drug; "allergic to erythromycin, use caution" is not
                at = says[0][0] if says else -1
                mine = [c for c in live[at + 1:] if MED_CUE.search(c) and not any(d.search(c) for _, d in L.MED_RE) and not re.search(r"\bcaution\b", c, I) and (not allergy or THE_SAME.search(c))][:1]
            told = [c for c in mine if not REFUSED.search(c) or KEEP_ON.search(c)]
            if mine and not told:
                refused(f"medications[{n}]", mine[0])
            if not told:
                continue
            clause = told[0]
            m = rx.search(clause)
            lead = main[:main.find(clause) + (m.start() if m else len(clause))]          # "stop timolol and start brimonidine": the verb nearest before the drug
            cues = [c.group(0) for c in MED_CUE.finditer(lead)] or [clause]
            said = clause[:m.start()] if m else ""
            # "stop brimonidine, timolol twice a day": that stop is another drug's
            stop_here = bool(sr.TAKES_OUT.fullmatch(sent)) or bool(STOPS.search(cues[-1])) and (bool(MED_CUE.search(said)) or not (sr.FREQ.search(clause) or NEW_ONE.search(clause))) and not KEEP_ON.search(clause) and not NOT_THAT_ONE.search(lead)
            where = filed["meds"] + (" ; " + filed["plan"] if stop_here else "")
            have = rx.search(where) or n in where.lower()          # a brand name may be filed under its generic name
            heard(f"medications[{n}]", not have and not rx.search(asked), "a stopped medication" if stop_here else "a prescription" if _plain_rx(n, rx, sent, after, text) else "a medication", sent)
        # --- orders and referrals
        tests = {n for c in live for n in _named(c)[0]}
        for n, rx in ORDER_RX:
            if n not in tests:
                continue
            hit = next((c for c in live if rx.search(c) and not PAST.search(c) and not REFUSED.search(c)
                        and (any(not reported(c, m) for m in rx.finditer(c))
                             or next((x for x in live[live.index(c) + 1:] if AGAIN.search(x) and not any(o.search(x) for _, o in ORDER_RX)), None))), None)
            if n == "a1c" and A1C_RESULT.fullmatch(sent) and not A1C_AGAIN.search(" ".join(spans[i + 1:])) \
                    and ("," not in sent or re.search(r"\b(?:message|letter|note|know)\b", filed["plan"], I)):      # the message itself must be in the note
                hit = None
            if hit and (ORDER_CUE.search(main) or AGAIN.search(main)):
                # a test done today does not stand for the one to repeat later
                where = filed["next"] if _later(hit) or _later(main) and any(reported(hit, m) for m in rx.finditer(hit)) else filed["orders"]
                eye, next_too = _eye_lost(rx, _whole_request(hit, main), after, orders, typed)
                heard(f"orders[{n}]", (not rx.search(where) or bool(eye)) and not rx.search(asked), f"an order {eye}".strip(), f"{sent} {after}" if next_too else sent)
        if any((m := REFERRAL.search(c)) and not PAST.search(c) and not REFUSED.search(c) and not NOT_MINE.search(c[:m.start()]) for c in live):
            to = _services(sent)
            here = [o for o in orders if re.search(r"refer|send|biopsy|see (?:a|the)", o.title, I) or o.kind == "referral" or sr.CONSULT.search(o.title)]
            old = re.search(r"refer|send|biopsy|see (?:a|the)", filed["orders"], I)
            have = any(w in t.lower() for t in [*(o.title for o in here), *typed] for w in to) if to else old or here
            eye, next_too = _eye_lost(re.compile("|".join(to), I), _whole_request(next((c for c in live if REFERRAL.search(c)), main), main), after, here, typed) if to else ("", False)
            heard("orders[referral]", (not have or bool(eye)) and "referral" not in asked, f"a referral {eye}".strip(), f"{sent} {after}" if next_too else sent)
        # --- procedures, done today or planned
        for k, clause in enumerate(live):
            c = coverage_more.VACCINE.sub(" ", redness.within(paper_words.left(clause, sent), main))      # "PA for the SLT right eye" was not done
            no = REFUSED.search(coverage_more.smooth(clause, main))
            if no:                                        # "that's fine, we won't inject today" takes the earlier plan back
                for n, rx in L.PROC_RE:
                    if rx.search(c):                      # ... but not one that was given
                        field = f"procedures[{n}]"
                        stays = [x for x in out.get(field, []) if not coverage_more.takes_back(clause, x[2], rx)]
                        refused(field, clause)
                        out[field] += [x for x in stays if x not in out[field]]
            if coverage_more.past(clause) or no \
                    or not (L.COMPLETED.search(main) or L.PLANNED.search(main) or GO_AHEAD.search(main) or re.search(r"\b(now|today)\b", main, I)):
                continue
            for n, rx in L.PROC_RE:
                said = [m for m in rx.finditer(c) if (not taught(live, k, clause.find(m.group(0))) or GO_AHEAD.search(sent)) and not re.match(r"\s*scars?\b", c[m.end():], I)]
                if said and not (n == "punctal plugs" and "punctal" not in c.lower()):
                    treated(f"procedures[{n}]", rx, sent)
                    break
        # --- the return visit
        when = sr.intervals(main) or SOON.search(main) or returns.next_day_return(main, dt.date(2000, 1, 1))        # "in 24 hours"
        back = [c for c in live if RETURN.search(HERE_FOR.sub(" ", c)) and not PAST.search(c) and not REFUSED.search(c)]
        if when and not moved and (back or returns.named_visits(main)):          # "Annual exam in 1 year." names a visit without "return"
            back_again(main, sent)          # a condition may stand between two visits: "in 2 weeks, sooner if it hurts, then in 6 months"
        # --- abnormal findings
        flat, to = " ".join(sent.split()), 0
        shown = [m.span() for q in [*unheld, *apart] for m in re.finditer(re.escape(q), flat)]
        elsewhere = any(missing and words.startswith(sent) for f, L in out.items() if not f.startswith("findings[") for missing, _, words in L)
        for k, clause in enumerate(live):
            to = main.find(clause, to)                     # where this clause stands in the sentence
            if PAST.search(clause) or REFUSED.search(clause) and not STILL_THERE.search(clause) \
                    or sr.PLANNED.search(clause) and not sr.NOW.search(clause):
                continue
            if test_results.covers(text, findings, clause):      # "B scan left eye shows no detachment" stands with the tests
                continue
            for n, rx in _named(clause)[1]:
                said = [m for m in rx.finditer(clause) if not (n in COMPLICATIONS and taught(live, k, m.start())) and not ABSENT_BEFORE.search(clause[:m.start()])
                        and not ABSENT_AFTER.match(clause[m.end():])]
                # the exam question says more: the structure, the eye, and one press files it
                if elsewhere or not any(CARE_BESIDE.search(c) and not said_findings.STRUCTURE.search(c) for c in (*live[max(0, k - 1):k], *live[k + 1:k + 2])):
                    said = [m for m in said if not any(a <= (at := len(" ".join(main[:to + m.end()].split()))) <= b for a, b in shown)]
                if said and not rx.search(asked) and not _finding_filed(rx, sr.sides(clause) or sr.sides(sent), findings):
                    heard(f"findings[{n}]", True, "a finding", sent)
    # weaker wordings only ever add a question about something nothing above asked about
    for f, what, words in coverage_more.unfiled(text, orders, filed, asked, billing or result.billing):
        if not any(missing for missing, *_ in out.get(f, [])):
            out[f] = [(True, what, words)]
    # any drug of the spoken plan that the screen could offer as a prescription, whatever its wording: also one the lists above do not know
    for f, words in own_words.in_the_plan(text):
        n = f[f.index("[") + 1:-1]
        if not any(missing for k in (n, *n.split("-")) for missing, *_ in out.get(f"medications[{k}]", [])) and not own_words.names(n, filed["meds"]) and not own_words.names(n, asked):
            back = next((x for x in spans if sr.TAKES_OUT.fullmatch(x) and own_words.names(n, x)), None)      # taken out again later on: still asked about, but no prescription is offered
            out[f] = [(True, "a stopped medication", " ".join(back.split())) if back else (True, "a medication", words)]
    title = lambda f: "Follow-up" if f == "follow_up" else (n := f[f.index("[") + 1:-1])[0].upper() + n[1:]  # noqa: E731
    items = []
    for f, said in out.items():
        lost = [x for x in said if x[0]]
        if lost:
            quotes = " and ".join(f'"{w}"' for _, _, w in lost)
            items.append(("uncertain", f, f"{title(f)}: {lost[-1][1]} was dictated ({quotes}) but is not in the draft"))
    # "exam normal except ...": a lost exception, and a sentence nothing could be filled in from
    items += normal_exam.questions(text, findings, {f for _, f, _ in items}, result.billing.icd10_codes)
    # findings said one by one ("cornea clear both eyes"): what neither the provider nor fill() could place. Another finding, or a procedure, that is
    # asked about with the same sentence does not stand for it
    rx = {f"findings[{n}]": r for n, r in LESION_RX}
    words = [q for q in unheld if q not in asked and not any(q in m and (rx[f].search(q) if f in rx else f.startswith("findings[") or not said_findings.exam_words(q)) for _, f, m in items)]
    items += [said_findings.ask(words)] if words else []
    # "exam unchanged from last visit": the last signed findings are offered there, and filed only by a press
    items += unchanged.questions(text, findings)
    items += coverage_more.injections(text, findings, filed, orders, asked, items)
    # "refill all drops", "same plan as last time": what it stands for is written elsewhere (review_protocol.py shows it)
    items += same_again.questions(text, findings, result.follow_up if follow_up is ... else follow_up)
    # last: a treatment given today or a drug with its own dosing that is in no entry and in no question by now
    return items + left_out.questions(text, orders, billing or result.billing, " ; ".join(typed), findings.plan_text or "", filed["meds"], asked, items)
