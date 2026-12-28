"""What the patient really takes, as somebody said it at the visit, compared with the medication list.

"He stopped latanoprost himself two months ago because it burned. He takes tamsulosin." was in the dictated text and nowhere else: the list still said latanoprost, no check knew
the tamsulosin, and the next visit's answers were wrong. Now the page shows one line for each such sentence, and each press files exactly what its button says (Workspace: MedsSaid).

- read(text): the statements of a text. The grammar is closed: the medicines are found first (NAMES), and every other word of the sentence must belong to one of the forms below.
  A sentence that begins like one and goes on with words we do not know is only quoted ("named"), never a line with a press. Not read at all: a relative's medicines, "if" and
  "should", questions, what is over ("was on", "used to take"), and what the plan orders (med_list.py asks about that in the signing window).
- compare(statements, list, plan): what the list lacks ("add"), what he does not use ("off"), what he uses in another way ("use"), what he uses again ("again"), and what
  nobody can place on ONE line ("named", with the reason). What agrees with the list is nothing at all.
- taken(text, list): the medicines he takes that the list does not hold. They count in the drug check of the visit, pressed or not (drug_check.visit). Counting may be generous.
- An entry never: a wrong line is worse than a missed one. To understand more add WORDS or a whole form, never let an unknown word pass.
"""
import datetime as dt
import difflib
import hashlib
import re
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

from . import cds, drug_labels, med_list
from . import scribe_review as sr

I = re.I
TASK = "Check the medication list with the patient"      # what nobody pressed at the visit (told_meds_routes.at_signing)

# ---------- names ----------
CLASSES: dict[str, frozenset] = {}      # "a blood thinner" -> the medicines that are one


def _table() -> dict[str, str]:
    """Every name -> one name for all that are the same medicine."""
    out, part = {}, 0
    for line in (Path(__file__).parent / "coding_data" / "medicine_names.txt").read_text().splitlines():
        if line.startswith("="):
            part += 1
        elif part == 2 and line.strip():
            CLASSES[line.split(":")[0]] = frozenset(x.strip() for x in line.split(":")[1].split(","))
        elif line.strip() and not line.startswith("#"):
            first, _, more = line.partition(":")
            for n in filter(str.strip, (first, *more.split(","))):
                out[" ".join(n.lower().split())] = first.strip()
    for n, holds in cds.NAMES.items():
        if n not in _NOT_ALONE:
            out.setdefault(n, " + ".join(sorted(out.get(x, x) for x in holds)))
    for n in drug_labels.OTHER.replace("\n", " ").split(","):
        n = " ".join(n.split())
        if n in _TEARS:
            out[n] = "artificial tears"
    for n, holds in _TWO.items():
        out[n] = " + ".join(sorted(holds.split()))
    return out


_NOT_ALONE = {"pred", "gent", "mino", "bleph", "clear eyes", "iodine", "contrast", "contrast dye", "dye"}
_TEARS = set("artificial tear, artificial tears, tears, lubricant, refresh, systane, soothe, theratears, genteal, blink, optive, retaine, ivizia, hylo, carboxymethylcellulose, tears naturale, celluvisc".split(", "))
# two medicines in one bottle or one capsule, by the names of both
_TWO = {"jalyn": "dutasteride tamsulosin", "alphagan p": "brimonidine", "dorzolamide timolol": "dorzolamide timolol", "timolol dorzolamide": "dorzolamide timolol", "brimonidine timolol": "brimonidine timolol", "timolol brimonidine": "brimonidine timolol",
        "brinzolamide brimonidine": "brinzolamide brimonidine", "netarsudil latanoprost": "netarsudil latanoprost", "dutasteride tamsulosin": "dutasteride tamsulosin", "hyzaar": "losartan hydrochlorothiazide", "losartan hydrochlorothiazide": "losartan hydrochlorothiazide", "losartan hctz": "losartan hydrochlorothiazide"}
NAMES = _table()
# what the clinic gives itself: treatments (treatments.py), never a line of what somebody takes at home
CLINIC = frozenset(NAMES.get(n, n) for n in """eylea eylea_hd avastin vabysmo lucentis beovu syfovre izervay susvimo ozurdex iluvien yutiq xipere dexycu triesence kenalog botox tropicamide phenylephrine cyclopentolate_and_phenylephrine fluorescein proparacaine
    tetracaine povidone-iodine betadine lidocaine mitomycin bevacizumab aflibercept ranibizumab faricimab brolucizumab pegcetacoplan triamcinolone""".replace("_", " ").split())
_AMOUNT = r"(?:\d+(?:[.,]\d+)?|\.\d+|half a|one|two)[ -]?(?:%|percent\b|mg/ml\b|mg\b|milligrams?\b|mcg\b|micrograms?\b|grams?\b|units?\b|iu\b)"
_FORM = r"(?:eye )?(?:drops?|gtts?|ointment|gel|tablets?|tabs?|pills?|capsules?|caps?|patch(?:es)?|injections?|inhaler|spray|cream)"
_ONE = "|".join(re.escape(n).replace(r"\ ", r"[ /-]").replace("'", "['\u2019]?") for n in sorted(NAMES, key=len, reverse=True))
MED = re.compile(rf"(?<!\w)(?<!non-)(?:(?:the|his|her|a|an|some|any|generic|oral|low[- ]dose|daily|prescription|over[- ]the[- ]counter|(?:one|two|a|1|2) drops? of)\s+){{0,3}}(?P<name>(?:{_AMOUNT}\s+(?:of\s+)?)?(?P<n>{_ONE})(?![\w])(?!['\u2019]s\b)(?:\s+(?:xl|xr|er|sr|xe|pf|p(?=\s*(?:$|[.,;]))|succinate|tartrate|maleate|acetate|sulfate|sodium|calcium|hcl))?(?:,?\s+{_AMOUNT}|\s+81\b)?)(?:\s+{_FORM}(?![\w]))?", I)
# "is there anything to read here at all": asked first, on every dictation
_QUICK = re.compile(r"\b(?:list|tak(?:es?|ing)|us(?:es?|ing)|uses|used|on|stopped|quit|discontinued|ran out|run out|is out of|came off|gave up|started|put|never|no longer|miss(?:es|ed)|skips?|forgets?|meds|medications?|medicines?|pharmacy|insurance|shares|borrows|pick(?:ed)? up|began|begun|"
                    r"resumed|restarted|back on|gave|given|prescribed|switched|changed|took|taken|burns|burned)\b", I)

# ---------- the words of a sentence ----------
_WHO = r"(?:(?:the |this |my |our )?(?:patient|pt)|he|she|(?:mr|mrs|ms|miss)\.? [a-z]+)"
_NUM = r"(?:\d+|an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|a few|several|a couple(?: of)?)"
_MONTH = r"(?:january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)\.?"
_UNIT = r"(?:days?|weeks?|months?|years?)"
_ABOUT = r"(?:about |around |almost |nearly |over |more than |at least |the (?:last|past) )?"
_WHEN = rf"(?:(?:early |late |mid[- ]?)?{_MONTH}(?: \d{{4}})?|\d{{4}}|(?:last|this) (?:week|month|year|spring|summer|fall|autumn|winter|{_MONTH})|(?:his|her|the) last visit|the (?:spring|summer|fall|winter)|childhood|\[DATE\])"
_AGO = rf"{_ABOUT}{_NUM} {_UNIT} ago"
_OFTEN = (r"(?:(?:once|twice|(?:one|two|three|four|five|six|1|2|3|4|5|6) times?)(?:,? (?:a|per|each|every) (?:day|night|week)| daily| weekly)|(?:a|per|each) (?:day|night|week)|daily|weekly|nightly|every (?:other )?(?:day|night|morning|evening|week)|"
          r"every (?:\d+|one|two|three|four|six|eight|twelve) (?:hours|weeks)|(?:both )?mornings? and nights?|before bed|(?:only )?in the mornings? and (?:at night|at bedtime|in the evenings?|evenings?)|mornings? and (?:nights?|evenings?)|(?:only )?at (?:night|bedtime)|(?:only )?in the (?:morning|evening)s?(?: only)?|b\.?i\.?d\.?|bd|q12h|t\.?i\.?d\.?|q\.?i\.?d\.?|qd|qhs|qam|qpm|prn|as needed|when needed|a day|with (?:breakfast|lunch|dinner|supper|meals)(?: and (?:breakfast|lunch|dinner|supper))?)")
_OFTEN = rf"(?:(?:p\.?o\.?|by mouth),? )?{_OFTEN}"
_EYE = r"(?:(?:only |just )?(?:in |to |for )?(?:(?:the|his|her) )?(?:(?:right|left) eye|both eyes|od|os|ou|each eye)(?: only)?|(?:only )?(?:in|on) the (?:right|left)(?: side)?(?: only)?(?! \w))"
_DOC = r"(?:(?:the|his|her|a|an|another|some|outside|other) )*(?:(?:eye |heart |family |primary(?: care)? |outside |other |regular )*(?:doctor|physician|provider|surgeon|np|pa)|pcp|gp|primary(?: care)?|internist|\w+ologist|psychiatrist|pediatrician|urologist|optometrist|cardiology|urology|neurology|urgent care|emergency room|er|hospital|nursing home|facility|dr\.? \w+)"
_KIN = (r"(?:wife|husband|spouse|partner|(?:step)?(?:mother|father|mom|mum|dad|brother|sister|son|daughter)|parents?|siblings?|twins?|boss|student|co-?worker|colleague|teacher|landlord|kids?|child(?:ren)?|grand\w+|aunt|uncle|cousin|niece|nephew|friend|neighbou?r|roommate|relatives?|family|in-laws?|girlfriend|boyfriend|fianc\w+|"
        r"caregiver|(?<=his )(?:dog|cat)|(?<=her )(?:dog|cat))")
_HIS_KIN = re.compile(rf"\b{_KIN}(?:['\u2019]?s)?\b(?!\s+(?:doctor|physician|medicine|practice|history of))", I)
_FEMALE = {"wife", "mother", "mom", "mum", "sister", "daughter", "stepmother", "stepmom", "stepsister", "stepdaughter", "aunt", "niece", "grandmother", "granddaughter", "girlfriend"}
_MALE = {"husband", "father", "dad", "brother", "son", "stepfather", "stepdad", "stepbrother", "stepson", "uncle", "nephew", "grandfather", "grandson", "boyfriend"}
_THEN = r"(?:p\.?o\.?|without fail|faithfully|religiously|as (?:prescribed|directed)|(?:to (?:help (?:him |her )?)?|for )sleep|now|currently|also|too|as well|at the moment|right now|at home|by mouth|these days|regularly|over the counter|otc)"
_SELF = r"(?:(?:by )?(?:himself|herself)|on (?:his|her) own)"
# "for his prostate": a few words that say what for. None of these may be among them
_NOT_FOR = (r"(?!(?:no|not|now|if|but|or|then|until|unless|today|tonight|tomorrow|next|first|surgery|dilation|procedure|mri|scan|test|exam|angiogram|injections?|appointment|flight|trip|dentist|wrong|reason|every|days?|weeks?|months?|years?|hours?|while|when|because|"
            r"start\w*|stop\w*|right|left|once|twice|daily|life|since" + rf"|{_KIN})\b)")
_BODY = r"(?:(?:right|left) (?:leg|knee|hip|arm|foot|hand|shoulder|ankle|side|ear|kidney|lung)|(?:pain|redness|dryness|pressure) in (?:the|his|her) (?:right|left) eye)"
_FOR = rf"for (?:(?:his|her|the|an?|some) )?(?:{_BODY}|{_NOT_FOR}[a-z][a-z'-]*(?: (?:and |of |the )?{_NOT_FOR}[a-z][a-z'-]*){{0,3}})"
_SINCE = rf"(?:since (?:about )?(?:{_WHEN}|{_AGO})|for {_ABOUT}{_NUM} {_UNIT}(?: now)?|(?:it was |was )?started (?:it )?(?:in |on )?(?:{_WHEN}|{_AGO})|about {_NUM} years(?: now)?|{_AGO}|in {_WHEN}|(?:last|this) (?:week|month|year|spring|summer|fall|winter)|since (?:(?:his|her|a|the) )?(?:last )?(?:stent|stroke|heart attack|bypass|surgery|operation|transplant|diagnosis)(?: in {_WHEN})?|recently|for (?:many |several |some )?(?:years|months)(?: now)?|long[- ]term)"
_FROM = rf"(?:(?:prescribed |given )?(?:from|by|per) {_DOC}|from (?:the|a) (?:pharmacy|drug ?store)|from (?:mexico|canada|abroad|online|the internet))"
_TAIL = rf"(?:,?\s+(?:and )?(?P<@eye>{_EYE})|,?\s+(?P<@often>{_OFTEN})|,?\s+(?:{_THEN}|{_SINCE}|{_FROM}|{_FOR}|and nothing else))"
_MEDS = r"<\d+>(?:(?:\s*,\s*(?:and\s+)?|\s+and\s+|\s*&\s*|\s*/\s*)<\d+>)*"
_MEDS_OR = r"<\d+>(?:(?:\s*,\s*(?:(?:and|or)\s+)?|\s+(?:and|or)\s+|\s*&\s*|\s*/\s*)<\d+>)*"
_ADV = r"(?:(?:also|still|now|currently|already|just|only|really|recently|regularly) )*"


_OWN = re.compile(rf"<(\d+)>((?:,?\s+(?:{_OFTEN}|{_EYE})){{1,2}})(?=\s*(?:,|;|\band\b|,\s*and\b)\s*<\d+>)", I)


def _tails(n: int = 4) -> str:
    return "".join(rf"(?:{_TAIL.replace('@', 'abcdefgh'[i])})?" for i in range(n))


_ON = r"(?:on|taking|using)"
TAKES = [re.compile(p, I) for p in (
    rf"(?:{_WHO} )?{_ADV}(?:takes|uses|taking|using) (?P<meds>{_MEDS})(?P<tail>{_tails()})",
    rf"(?:{_WHO}|(?:patient|pt))(?:(?:'s| is)(?: \w+ing)?? {_ADV}{_ON}|(?:'s| has) {_ADV}been {_ADV}{_ON}| {_ADV}{_ON}) (?P<meds>{_MEDS})(?P<tail>{_tails()})",
    rf"(?:has )?{_ADV}been {_ADV}{_ON} (?P<meds>{_MEDS})(?P<tail>{_tails()})",
    rf"{_WHO} {_ADV}(?:(?:has|was|is|has been|had been) )?{_ADV}(?:(?:been )?(?:started|put|placed)(?: back)?(?: on| taking| using)?|began(?: taking| using)?|begun(?: taking| using)?) (?P<meds>{_MEDS})(?P<tail>{_tails()})",
    rf"{_DOC} (?:has )?{_ADV}(?:(?:put|started|placed) (?:him|her|the patient) on|has (?:him|her|the patient) on|started|added|prescribed(?: (?:him|her))?) (?P<meds>{_MEDS})(?P<tail>{_tails()})",
    rf"(?:(?:current|outpatient|his|her|the|other|systemic|home|general|active|outside|ocular|eye|oral|new|rx) )*(?:meds?|medications?|medicines?|drops?|medication list|rx|otc)(?: (?:are|include|is)|\s*:)? (?P<meds>{_MEDS})(?P<tail>{_tails()})",
    rf"on (?P<meds>{_MEDS})(?P<tail>{_tails()})",
)]
_AGAIN = [re.compile(p, I) for p in (
    rf"{_WHO} {_ADV}(?:(?:has|is) )?{_ADV}(?:restarted|resumed|went back (?:on|to)|gone back (?:on|to)|back on)(?: taking| using)? (?P<meds>{_MEDS})(?P<tail>{_tails()})",
    rf"{_WHO} {_ADV}(?:(?:is )?(?:taking|using|on)|takes|uses) (?P<meds>{_MEDS}) again(?P<tail>{_tails()})",
)]
_OVER = rf"(?:,?\s+(?:{_SELF}|as (?:we |you )?(?:asked|instructed|advised|told|directed)|any ?more|any longer|yet|at all|{_AGO}|since {_ABOUT}(?:{_WHEN}|{_AGO})|in {_WHEN}|(?:last|this) (?:week|month|year|spring|summer|fall|winter)|recently|a while (?:ago|back)|now|either|{_EYE}|over the {_WHEN}|over the (?:spring|summer|fall|winter)|in the hospital))"
# the reason in his own words: every word of it known, so that nothing in it can turn the sentence round ("because it burned and takes it again")
_REASON = (r"(?:it|its|they|he|she|his|her|him|them|the|a|an|of|and|or|with|to|for|in|too|very|really|so|much|bad|badly|always|all|was|were|is|are|had|has|got|gets|gave|made|makes|make|felt|feels|caused|causes|causing|did(?:n['\u2019]?t| not)|could(?:n['\u2019]?t| not)|does(?:n['\u2019]?t| not)|"
           r"side|effects?|eyes?|eyelids?|lids?|skin|lashes|eyelashes|vision|red|redness|burn\w*|st[iu]ng\w*|itch\w*|hurts?|pain\w*|irritat\w*|blurr\w*|dry|dryness|water\w*|tear(?:s|ing)|swell\w*|swollen|dark\w*|"
           r"cough\w*|wheez\w*|breath\w*|short|shortness|lungs?|asthma|copd|pulse|heart|rate|slow|low|blood|pressure|dizz\w*|faint\w*|tired\w*|fatigue|weak\w*|headaches?|nause\w*|vomit\w*|stomach|rash|taste|bitter|sleep\w*|"
           r"depress\w*|cost|costs|price|expensive|money|afford|insurance|cover\w*|pay|copay|high|help\w*|work\w*|kidney|stones?|tingling|fingers|bleed\w*|bruis\w*|bradycardia|hypotension|forgot|pregnan\w*|allerg\w*|reaction|\d{1,3})")
_WHY = (rf"(?:,?\s+(?P<why>(?:because(?: of)?|since(?= (?:it|they|he|she)\b)|due to|as(?= (?:it|they|he|she)\b)|for(?= (?:side effects|cost|bradycardia|asthma|low|slow)))(?:,? {_REASON}){{1,14}}|"
        r"(?:it (?:is|was) |it's )?too (?:expensive|costly)|(?:it|they) (?:burned|burns|stung|stings|hurts?|itched|made (?:his|her) eyes? (?:red|burn|itch|sting|hurt))))")
OFF = [re.compile(p, I) for p in (
    rf"{_WHO} denies (?:taking|using|being on) (?P<meds>{_MEDS_OR})(?P<tail>{_OVER}{{0,3}}){_WHY}?",
    rf"(?:{_WHO} )?{_ADV}(?:has |is )?{_ADV}(?:(?:finished|completed)(?: (?:the|his|her|a) (?:course|bottle) of)?|(?:finished|done) with) (?P<meds>{_MEDS})(?P<tail>{_OVER}{{0,3}}){_WHY}?|(?!)(?P<how>)",
    rf"(?P<meds>{_MEDS}) (?:is|are) (?:finished|done|completed)(?P<tail>{_OVER}{{0,3}}){_WHY}?",
    rf"(?:{_WHO} {_ADV}(?:has |had |has been |)|(?=.*(?:\bago\b|{_SELF}))){_ADV}(?P<how>stopped|quit|discontinued|ran out of|run out of|came off(?: of)?|gave up)(?: taking| using)? (?P<meds>{_MEDS_OR})(?P<tail>{_OVER}{{0,3}}){_WHY}?(?P<late>(?:,? {_SELF}|,? {_AGO})?)",
    rf"{_WHO}(?:'s| is) {_ADV}(?P<how>out of) (?P<meds>{_MEDS_OR})(?P<tail>{_OVER}{{0,3}}){_WHY}?",
    rf"(?:{_WHO}(?:'s| is)|{_WHO} isn['\u2019]?t|{_WHO}) {_ADV}(?:(?:not|no longer) {_ADV})?(?<!\bis )(?<!'s )(?:taking|using|on) (?P<meds>{_MEDS_OR})(?P<tail>{_OVER}{{0,3}}){_WHY}?",
    rf"{_WHO} (?:has(?:n['\u2019]?t| not)|never) (?:been )?(?:used|taken|using|taking|on|filled|started|picked up|gotten|tried) (?P<meds>{_MEDS_OR})(?P<tail>(?:{_OVER}|,?\s+for {_ABOUT}{_NUM} {_UNIT}(?: now)?|,?\s+in {_ABOUT}{_NUM} {_UNIT}){{0,3}}){_WHY}?",
    rf"{_WHO} {_ADV}(?:does(?:n['\u2019]?t| not)|did(?:n['\u2019]?t| not)|no longer|never) {_ADV}(?:takes?|uses?|used|took|fill(?:ed)?|start(?:ed)?|pick(?:ed)? up|got|get) (?P<meds>{_MEDS_OR})(?P<tail>{_OVER}{{0,3}}){_WHY}?",
    rf"(?:{_DOC}|they) (?:has |have )?{_ADV}(?:(?P<how>stopped|discontinued)|(?:took|taken) (?:him|her|the patient) off(?: of)?|(?:told (?:him|her|the patient) to|had (?:him|her)|made (?:him|her)) stop(?: taking| using)?) (?P<meds>{_MEDS_OR})(?P<tail>{_OVER}{{0,3}}){_WHY}?",
    rf"(?P<meds>{_MEDS}) (?:was|were|has been) (?P<how>stopped|discontinued)(?P<tail>(?: by {_DOC}|{_OVER}){{0,3}}){_WHY}?",
    rf"{_WHO}(?:'s| is|(?:'s| has) been) {_ADV}off(?: of)? (?P<meds>{_MEDS_OR})(?P<tail>(?:{_OVER}|,?\s+for {_ABOUT}{_NUM} {_UNIT}(?: now)?){{0,3}}){_WHY}?",
)]
# told about the list itself: "Take latanoprost off his list.", "Add tamsulosin to his medications."
_LIST = r"(?:(?:his|her|the) )?(?:(?:medication|medicine|drug|med|current) )*(?:list|medications?|meds|medicines)"
ON_LIST = re.compile(rf"(?:please )?(?:add|put|enter|write) (?P<meds>{_MEDS})(?P<tail>{_tails(2)}) (?:to|on|onto|in|into) {_LIST}", I)
OFF_LIST = re.compile(rf"(?:please )?(?:(?:take|cross) (?P<meds>{_MEDS}) (?:off|from)(?: of)?|(?:remove|delete|drop) (?P<also>{_MEDS}) (?:from|off)|(?P<third>{_MEDS}) (?:can|should|must|needs to) (?:come|go|be taken) off(?: of)?) {_LIST}", I)
_NOT_SO = re.compile(r"\b(?:not|no longer|isn['\u2019]?t|never|hasn['\u2019]?t|doesn['\u2019]?t|didn['\u2019]?t|stopped|quit|discontinued|out of|came off|gave up|off|to stop|stop|denies|finished|completed|done)\b", I)
_ONLY_SO = re.compile(r",?\s+(?:and )?(?:not|instead of|rather than) (?:just |only )?(?:once|twice|" + _OFTEN + rf"|{_EYE})$", I)
# the medicines in general, or somebody else's: nobody can say which line, so the words alone
_DROPS = r"(?:(?:the|his|her|any|both|all(?: of)?(?: the| his| her)?|those|these) )?(?:<\d+>|(?:glaucoma |pressure |eye |morning |evening |night(?:time)? |bedtime )?(?:drops?|meds|medicines?|medications?))"
_ONCE = rf"(?:this (?:morning|evening|week)|today|yesterday|last night|tonight|yet|(?:for|in) (?:the (?:last|past) )?(?:a|one|1|two|2|three|3|a few|a couple of|several) (?:days?|nights?|doses?))"
LOOSE = [re.compile(p, I) for p in (
    rf"{_WHO}(?:'s| is| has| did| hasn['\u2019]?t| isn['\u2019]?t| didn['\u2019]?t)(?: not)? (?:been )?(?:used?|tak(?:e|en|ing)|using|put in) {_DROPS} {_ONCE}\b.{{0,60}}",
    rf"{_WHO} {_ADV}(?:(?:often|sometimes|frequently|usually|always) )?(?:misses|skips|forgets|missed|skipped|is missing|is skipping|has been missing|has been skipping|admits (?:to )?(?:missing|skipping)|is not compliant with|is non-?compliant with|is not (?:very )?good (?:about|with)) .{{0,40}}?(?:{_DROPS}|doses?(?: of <\d+>)?)(?!\w).{{0,60}}",
    rf"{_WHO} {_ADV}(?:uses|takes|is (?:only )?(?:using|taking)) {_DROPS} (?:only |just )?(?:when|if|sometimes|occasionally|now and then|every now and then|irregularly|off and on|on and off|about half|half|most days|some days|as needed|once|twice|{_OFTEN})\b.{{0,60}}",
    rf"{_WHO} {_ADV}(?:only |just )(?:uses|takes) {_DROPS}(?!\w).{{0,60}}",
    rf"{_WHO} {_ADV}(?:uses|takes|is (?:using|taking)|shares|borrows|has been (?:using|taking)) (?:his|her) (?:\w+ )?{_KIN}['\u2019]?s .{{0,60}}",
    rf"{_WHO} {_ADV}(?:has |is )?(?:stopped|quit|ran out of|out of|not (?:using|taking)|not (?:used|taken|been using|been taking)|came off|does(?:n['\u2019]?t| not) (?:use|take)|no longer (?:uses|takes|using|taking)) (?:{_DROPS})(?!\w).{{0,60}}",
    r"(?:off|out of|not (?:using|taking)) (?:all|any|both)(?: of)?(?: (?:his|her|the))? (?:\w+ )?(?:drops|meds|medications|medicines)\b.{0,40}",
    rf".{{0,60}}<\d+>.{{0,60}}\b(?:he|she) (?:has )?(?:just )?(?:stopped|quit|no longer (?:uses|takes))(?: (?:using |taking )?(?:it|them))?\b.{{0,60}}",
    rf"<\d+>\s*[:,-]+\s*(?:(?:he|she) )?(?:has )?(?:stopped|quit|ran out|not (?:using|taking)|never (?:filled|started|used|picked up)|no longer (?:using|taking|uses|takes)|only (?:uses|using|takes|taking)).{{0,60}}",
    rf"(?:stopped|quit) <\d+>.{{0,60}}|started (?:on |taking |using )?<\d+> (?:in |on |{_AGO}|last ).{{0,60}}",
    rf"(?:the|his|her) (?:pharmacy|pharmacist|insurance(?: company)?|plan) .{{0,60}}<\d+>.{{0,60}}",
    rf"{_WHO} {_ADV}(?:takes|uses|is on) (?:(?:a|an|some|two|three|the|his|her) )*(?:something|pills?|medicines?|medications?|meds|drops?|shots?|tablets?) (?:for|to) .{{0,60}}",
    rf"<\d+> was (?:switched|changed) to <\d+>.{{0,60}}|<\d+> was (?:increased|decreased|reduced|raised|lowered|cut)\b.{{0,60}}|{_WHO} {_ADV}(?:cuts|splits|halves|tapered|weaned) .{{0,20}}<\d+>.{{0,60}}|.{{0,30}}\bcomplian\w+ with <\d+>,? but not .{{0,40}}",
    rf"{_WHO} was (?:switched|changed) (?:from <\d+> )?to <\d+>.{{0,60}}|{_DOC} (?:switched|changed) (?:him|her) (?:from <\d+> )?to <\d+>.{{0,60}}",
)]
NONE = re.compile(rf"{_WHO} {_ADV}(?:takes|uses|is (?:on|taking|using)) nothing(?: at all| now| currently| at home)?|{_WHO} (?:{_ADV}(?:takes|uses|is (?:on|taking|using)) no|(?:is(?:n['\u2019]?t| not) {_ON}|does(?:n['\u2019]?t| not) (?:take|use)|denies(?: taking| using)?) (?:any|taking any)) (?:other |regular |prescription |eye )*(?:medicines?|medications?|meds|drops|drugs|pills)(?: at all| now| currently| at home)?", I)
# begins like a statement of the patient about a medicine; the rest is not understood
_BEGINS = re.compile(rf"(?:{_WHO}|{_DOC}) (?:{_ADV}|has |is |was |'s |had )*(?:not |no longer |never |does(?:n't| not) |did(?:n't| not) )?(?:been )?(?:tak(?:es?|ing)|us(?:es?|ing)|on|stopped|quit|discontinued|ran out of|out of|came off|gave up|started|restarted|resumed|put on|filled|used|took (?:him|her) off)\b[^<]{{0,40}}<\d+>", I)
_UNKNOWN = re.compile(rf"{_WHO}(?: {_ADV}(?:takes|uses)|(?:'s| is) {_ADV}{_ON}| was (?:started|put) on) (?:(?:a|an|the|some) (?:drug|medicine|medication|pill|drop)s? called )?(?P<x>[A-Za-z][a-z-]{{4,}}(?: (?:and )?[A-Z][a-z-]{{4,}})?)(?: {_AMOUNT})?(?P<tail>{_tails(3)})", I)

# a sentence that is about something else than what he takes today
_ODD = re.compile(r"\b(?:if|unless|should|would|could|may|might|can|will|wants?|wishes|asks?|asked|wonders?|thinks?|believes?|maybe|perhaps|possibly|probably|unsure|not sure|was on|were on|used to|in the past|previously|formerly|supposed to|"
                  r"plans?|going to|consider\w*|recommend\w*|advis\w*|discuss\w*|need(?:s|ed)? to|has to|have to|let'?s|we|i|i'?ll|i'?m|you|your|allergic|allergy|intolerant|denie[sd]|denying|history of|today|tomorrow|tonight|next)\b|\?", I)
_ODD_NAMED = re.compile(r"\b(?:if|unless|should|would(?!n?['\u2019]?t| not)|could(?!n?['\u2019]?t| not)|(?<!in )(?<!since )(?<!last )(?<!this )may|might|can(?!['\u2019]?t|not)|will|wants?|asks?|asked|wonders?|maybe|perhaps|was on|were on|used to|in the past|previously|formerly|plans?|going to|consider\w*|recommend\w*|advis\w*|discuss\w*|need(?:s|ed)? to|"
                        r"let'?s|we|i|i'?ll|i'?m|you|your|allergic|allergy(?! (?:season|shots?))|tomorrow|next)\b(?! (?:he|she) (?:remembers|needs|forgets|feels|wants|has))|\?", I)
_PLAN = re.compile(r"(?:^|[.;,\n]\s*)(?:assessment(?: and plan)?|impression|plan|a/p|a&p|recommendations?)\b(?=\s*(?:[:,.\-]|is\b|$|\w))|\b(?:(?:the|my) (?:assessment|plan|impression)(?= (?:(?:for )?today )?(?:is|will be)\b| ?:)|my plan\b)", I)
_BACK = re.compile(r"^\W*(?:no\b(?!t| (?:pain|floaters|flashes|other|cell|edema|new|change|known|afferent|corneal))|nope|not (?:him|her|that|the|true|quite|right)|sorry|actually|wait|correction|scratch|strike|i mean\w*|i meant|rather|never ?mind|my mistake|my bad|oops|excuse me|let me|"
                   r"that(?:'s| is| was) (?:not|wrong|incorrect|(?:his|her) )|(?:he|she) means|wrong|or rather|hold on|disregard|ignore|delete|erase|cancel that)\b|\b(?:scratch|strike|ignore|delete|erase|disregard) (?:that|this|the last)\b|\bmisspoke\b", I)
_OF_USE = re.compile(r"\b(?:start\w*|restart\w*|again|resum\w*|back on|back to|stop\w*|tak(?:es?|ing)|us(?:es?|ing)|quit|not|never|no longer|instead|switch\w*|chang\w*|still|off)\b", I)
_IT = re.compile(r"\b(?:it|them|that one|this one|both|the (?:drops?|pills?|medicine|medication))\b", I)
_TREATS = re.compile(r"\b(?:tak(?:es?|en|ing)|took|us(?:es?|ed|ing)|puts?|gets?|gives?|is on|back|again|start\w*|restart\w*|resum\w*|stopp?\w*|quit|never|not|no longer|switch\w*|still|finished|over|off)\b", I)
# The sentence behind a statement must surely be about something else, or there is no button: every list of ways to take a sentence back was walked past ("Hmm, no.", "Left eye only.", "Then his wife got him to go on with it.").
_PART = (r"(?:corneas?|conjunctivae?|scleras?|lids?|lashes|eyelids?|lens(?:es)?|iris|pupils?|anterior chambers?|chambers?|angles?|vitreous|maculas?|macs?|discs?|disks?|cups?|cup[- ]to[- ]disc|c/d|optic (?:nerves?|discs?)|nerves?|vessels|periphery|retinas?|fundus|"
         r"slit lamp|dilated exam|dfe|sle|exam|external|motility|eom|confrontation|visual fields?|fields?|oct|hvf|photos?|gonioscopy|gonio|pachymetry|b[- ]scan|tear (?:film|breakup time|break-up time)|tbut|schirmer|meibomian|papillae|cataracts?|iol|pciol)")
_VALUE = r"(?:visions?|visual acuity|acuity|b?cva|ucva|va|esr|crp|iops?|pressures?|t(?:onometry|app|a)|refraction|mrx|k(?:'s|s)|blood pressure|bp|pulse)"
_SIDE = r"(?:(?:the )?(?:right|left) eye|both eyes|od|os|ou|right|left)"
_NOTHING = re.compile(r"\W*(?:no|denies(?: any)?|without|he denies(?: any)?|she denies(?: any)?|(?:he|she) has no|there (?:is|are) no) (?:(?:new|other|current|recent|visual|ocular|eye|known|drug|significant|vision|further) )*(?:pain|floaters|flashes|complaints?|allergies|trauma|surger(?:y|ies)|changes? in vision|"
                    r"vision changes?|redness|discharge|itching|headaches?|diplopia|double vision|photophobia|symptoms|concerns|issues|loss of vision|vision loss)\b", I)
# "No retinopathy.", "Actually doing well today.", "Sorry for the delay.": they begin like a correction and are none
_NO_SIGN = re.compile(r"\W*(?:no|denies(?: any)?) (?:(?:new|known|other|active|recent|current|obvious|signs? of|evidence of|personal|significant|relative|sulfa|drug) )*(?:retinopathy|apd|rapd|asthma|copd|glare|h(?:a)?emorrhages?|drusen|falls?|fevers?|jaw (?:pain|claudication)|nausea|vomiting|(?:sulfa |drug )?allerg(?:y|ies)|"
                      r"family history(?: of [\w ]+)?|smoking|smoker|tobacco|alcohol|diabetes|hypertension|cataracts?|edema|cells?|flare|holes?|tears?(?: or \w+)?(?: on [\w ]+)?|breaks?|neovascularization|nvi|nvd|nve|rubeosis|guttae?|scar(?:ring)?|staining|ulcers?|infiltrates?|heart (?:disease|problems|block|failure)|kidney (?:stones?|disease|problems)|"
                      r"sleep apnea|migraines?|strokes?|seizures?|cancer|arthritis|lupus|rash|itching|burning|dryness|swelling|cough|wheezing|shortness of breath|dizziness|chest pain|weight loss|fatigue|numbness|weakness|trouble (?:reading|driving|seeing)|parkinson['\u2019]?s?(?: disease)?|afib|atrial fibrillation|"
                      r"glaucoma|maculopathy|keratitis|uveitis|iritis|detachment|traction|exudates?|injection)(?:,? (?:or|and|no) [\w ]+)?\W*|\W*(?:actually|sorry for the|wait time|sorry (?:about|for) the (?:delay|wait)) ?(?:is )?(?:doing (?:well|fine|great|ok(?:ay)?)|(?:the )?(?:delay|wait)|was long|feels (?:well|fine|good))(?: today)?\W*", I)
_TOPIC = re.compile(rf"\W*(?:(?:the|his|her|on|new|mild|early|dense|trace|\d\+?(?: plus)?) )*(?:{_SIDE}[:,]? )?(?:{_PART}|{_VALUE})\b|\W*{_SIDE}[:,]? 20/\d|\W*20/\d|"
                    r"\W*(?:assessment|impression|plan|a/p|a&p|a:|p:|exam|allerg(?:y|ies)|nkda|social history|family history|past (?:medical|ocular) history|pmh|poh|review of systems|ros)\b|"
                    r"\W*(?:he|she|the patient|patient|pt) (?:(?:also|now|still|has been) )?(?:complains? of|sees|reports? (?:no )?(?:blurr\w*|floaters|flashes|pain|glare)|has (?:(?:type (?:1|2|one|two)|high|a history of|bad|mild|severe) )*(?:diabetes|hypertension|blood pressure|asthma|copd|glaucoma|cataracts?|"
                    r"dry eyes?|arthritis|lupus|cholesterol|heart failure|atrial fibrillation|afib|kidney|sleep apnea|migraines?|cancer|trouble (?:reading|driving|seeing)|glare|blurr\w*)|is (?:here|allergic|diabetic|pregnant|doing well|happy|retired|a )|wears|smokes|drives|works|lives|had (?:cataract|laser|lasik|retina|eye) ?\w*|"
                    r"failed|noticed|notices|was seen|was last seen|returns|presents|comes in)\b|"
                    r"\W*(?:here (?:for|today)|follow[- ]?up|glaucoma|dry eyes?|return|rtc|follow|blood pressure is|blurry|vision is|this is (?:his|her) (?:\w+ )?(?:visit|injection)|last (?:visit|injection|exam|a1c)|a1c|blood sugar|sugars?|quiet eyes?|eyes? (?:are |is )?quiet)\b", I)
# a finding or a complaint, whatever stands around it, as long as no word looks back at the sentence before
_SIGNS = re.compile(rf"\b(?:{_PART}|{_VALUE}|\w*(?:edema|itis|opathy|plasia|scopy|metry|ectasia|algia|osis)|h(?:a)?emorrhages?|headaches?|cataracts?|swollen|loss of|guttae?|drusen|cells?|flare|injection|glaucoma|floaters|flashes|glare|tears|staining|pterygium|scar|pain|stroke|numbness|weakness|colou?r vision|lupus|diabetes)\b", I)
_TURNS = re.compile(rf"\b(?:it|its|that|this|them|they|those|he|she|him|his|her|hers|patient|pt|one|only|just|since|until|till|now|again|or|mean\w*|meant|rather|instead|make|was|were|not|n['\u2019]t|drops?|gtts?|medic\w*|meds|pills?|tablets?|bottles?|dose\w*|evenings?|mornings?|nights?|nightly|"
                    rf"daily|twice|once|weeks?|days?|months?|years?|ago|last|{_KIN}|stopp?\w*|quit|start\w*|continu\w*|resum\w*|went|back|still|used?|uses|using|tak\w+|off|over|finished|i|we|you|too|also|same|wrong|right\W*$|left\W*$)\b", I)
_REASONS = re.compile(r"\W*(?:it|they) (?:burned|burns|burn|stung|stings|sting|hurts?|itch(?:es|ed)?|made (?:his|her) eyes? (?:red|burn|itch|sting|hurt|water)|(?:was|were|is) (?:too )?(?:expensive|costly))\W*", I)
_CANCEL = re.compile(r"\b(?:other|different|wrong|last|next) (?:patient|chart|person|one)\b|\bnot (?:his|hers|him|her|true|right|correct)\b|\b(?:he|she) (?:does(?:n['\u2019]?t| not)|never did|used to)\b|\bused to\b|"
                     r"\b(?:his|her) \w+['\u2019]s\b|\bi mean\b|\bmake that\b|\bsays no\b|\bnever ?mind\b|\bforget (?:that|it)\b|\bthat was\b|\bthat(?:['\u2019]s| is) (?:the|his|her) ", I)
_GO_ON = re.compile(r"\b(?:(?:go|gone|going|get|put (?:him|her)|be|is) (?:right )?back|continu\w*|resum\w*|restart\w*|refill\w*|renew\w*|stay on|keep (?:using|taking|on)|(?:same|current) (?:drops?|meds|medic\w+|plan|regimen|treatment|therapy)|no changes?)\b", I)
# the patient, a doctor or the insurance does something with a medicine; not an order, not the record of a list
_USE = (r"(?:on|off|out of|takes?|taking|took|uses?|using|used|puts?|putting|gets?|got|given|gives|gave|injects|added|started|starts|began|filled|refilled|stopp?\w*|quit|d/c'?d|dc'd|discontinued|ran out|run out|threw|lost|cut|went down|afford|cover|doing|does|prescribed|switched|changed|"
        r"smokes|bought|buys|admits|non-?\s?complian\w*|non-?\s?adheren\w*|complian\w*|burn\w*)")
_SPOKEN = re.compile(rf"\W*(?:(?:\w+ ){{0,2}}(?:{_WHO}|{_DOC}|they|insurance)\b(?!\s*:).*?\b{_USE}\b|(?:self[- ]?)?(?:off|out of|not (?:on|taking|using)|on|taking|using|stopp?\w*|quit|d/c'?d|discontinued|non-?\s?complian\w*|non-?\s?adheren\w*|poor(?:ly)? (?:complian\w*|adheren\w*))\b.*<\d+>|"
                     rf"<\d+> (?:was|were|has been|got) (?:stopped|discontinued|too|started|added|lost)\b|.*\b(?:he|she|patient|pt)(?:['\u2019]s)?\b.*\b{_USE}\b|.*,? (?:is |now |currently )?on <\d+>(?: {_AMOUNT})?(?:$|,| since| for )|(?:medication changes|new)\b.*\b(?:stopped|started)\b)", I)
_SPOKEN_TOO = re.compile(r"\W*(?:.*\b(?:does take|endorses|has taken|wears|injects|gets|getting|gives (?:him|her)|helps|(?:recently |was )?added|increased|doubled|raised|lowered|reduced|decreased|dropped|down to|sealed|unopened|ran out|puts|putting)\b.*|<\d+>:? yes|(?:chronic |\+ ?)?<\d+> (?:use|usage)|.*<\d+>(?:,? \S+){0,4} since .*|"
                         r".*\bonly (?:medicines?|medications?|meds?|drops?|pills?) (?:is|are)\b.*|no (?:other )?(?:medicines|medications|meds|drops) (?:except|but|other than) .*|(?:new|recent) (?:medicines?|medications?|meds?)\b.*|changes? in (?:his |her )?(?:medicines|medications|meds)\b.*|<\d+>(?:,| is)? only .*|"
                         r".*<\d+>(?: \w+){0,3},? (?:and )?(?:he|she) (?:takes|uses) (?:it|that).*|every (?:day|night|morning|evening) (?:he|she) (?:takes|uses)\b.*)", I)
# "He was on warfarin, now on Eliquis.": one medicine in the place of another
_IN_PLACE = re.compile(r"\b(?:was on|were on|used to (?:take|use)|previously|formerly|switch\w*|changed|went from|gone from|traded|swapped|replaced|replaces|instead of|in place of)\b", I)
_NOT_YET = re.compile(r"\?|\b(?:if|whether|should|could|would|may|might|consider\w*|will|plans?|recommend\w*|discuss\w*|we|let'?s|tomorrow|today|when)\b", I)
_OF_IT = re.compile(rf"{_WHO} {_ADV}(?:has )?(?:never (?:really |even )?(?:used|opened|started|filled|took)|stopped(?: (?:using|taking))?|quit|no longer (?:uses|takes)|ran out of|does(?:n['\u2019]?t| not) (?:use|take)) (?:it|them|that)\b.{{0,60}}", I)
_NOT_TOLD = re.compile(r"^\W*(?:who|which|what|is|are|does(?! take)|do|did|has(?! (?:prostate|been|taken|\w+ trouble))|have|show|list|patients|people|everyone|every (?!day|night|morning|evening)|avoid|cannot|can't|doctor|remind)\b|\b(?:avoid|do not|don['\u2019]?t|cannot|toxicity|(?<!eye )by mistake|allergies|intoleran\w*|reacted|until|before the)\b", I)
_ORDERS = re.compile(r"\W*(?!changes? in )(?:continue|start|restart|resume|refill|renew|stop|increase|decrease|switch|change|add|use|take|try|prescribe|give|hold|discontinue|keep|order|send|call|check|rx|sent|recommend\w*|advised|instructed|discussed|return|see|consider)\b", I)
_LEAD = re.compile(rf"^(?:(?:and|so|well|also|by the way|oh|ok(?:ay)?|now|today|of note|note(?: that)?|fyi|addend(?:um|a)|turns out(?: that)?|history|hpi|interval history|subjective|(?:per|according to) (?:the |his |her )?(?:patient|pt|(?:wife|husband|spouse|partner|son|daughter|mother|father|mom|dad|brother|sister|caregiver|family))|"
                   rf"(?:the )?(?:patient|pt) (?:says|states|reports|tells (?:me|us)|told (?:me|us)|said|mentions|mentioned|admits)(?: that)?|(?:he|she) (?:says|states|reports|tells (?:me|us)|told (?:me|us)|said|mentions|mentioned|admits)(?: that)?)[,:]?\s+)+(?=\S)", I)
_SAYS_TAKING = re.compile(rf"^({_WHO}) (?:says|states|reports|mentions|admits(?: to)?) (?=(?:currently |also |still )?(?:taking|using|being on)\b)(?:being )?", I)
_REPORT = re.compile(rf"^(?:the |his |her )?(?P<kin>{_KIN}) (?P<verb>says|states|reports|tells (?:me|us)|mentions|thinks|believes|confirms)(?: that)? (?=(?P<who>he|she|the patient)\b)", I)
_SPLIT = re.compile(r"(?:\s*[,;]\s*(?:and |but )?|\s+(?:and|but) )(?=(?:(?:he|she|the patient) )?(?:(?:also|now|still|only|just|recently) )*(?:takes|uses|stopped|quit|ran out|is (?:now |also |still )?(?:on|taking|using|not (?:on|taking|using)|no longer|out of)|"
                    r"no longer|never|has not|hasn't|does not|doesn't|restarted|misses|skips|started|was (?:put|started) on)\b)", I)


# "Medications:" and what stands behind it, on its line (with semicolons) or on the lines below
_LISTED = re.compile(r"(?<![^\n.;])[ \t]*((?:(?:current|home|systemic|ocular|eye|oral|other|active|outside|outpatient|his|her|the) ){0,2}(?:meds?|medications?|medicines?|medication list|rx|otc))(?:[ \t]*\([^()\n]{1,30}\)(?=[ \t]*[:\n]))?(?:[ \t]*:[ \t]*|[ \t]+-[ \t]+|[ \t]*(?=\n))((?:[^\n]*[;|][^\n.]*\.?)|\n(?:[^\n]*(?:\n|$)){1,25}|(?<=- )[^\n.]*\.?)", I)
_HAS = re.compile(rf"{_WHO} {_ADV}(?:takes|uses|is (?:on|taking|using))\b", I)

# "She stopped the drops herself.", "He is not taking it any more.": the grammar of what is so already, no instruction wherever it stands
_DID = re.compile(rf"{_DOC} (?:has |had )?{_ADV}(?:stopped|discontinued|started|put (?:him|her) on|took (?:him|her) off)\b|{_WHO} (?:just |only )*(?:takes|uses|is (?:taking|using)) (?:[^,;]{{0,60}} )?(?:only|just)\b|{_WHO} {_ADV}only (?:takes|uses|using|taking)\b|{_WHO} {_ADV}(?:(?:has |have |had )?(?:already )?(?:stopped|quit|discontinued|ran out|run out|given up|gave up|never (?:started|took|used|filled|picked up))|(?:has|have) (?:been (?:out of|off)|not (?:been )?(?:taken|taking|used|using))|"
                  rf"no longer (?:takes|uses)|is (?:out of|off|not (?:taking|using|on)|no longer (?:taking|using|on))|(?:does not|doesn'?t) (?:take|use)|did(?: not|n'?t) (?:take|use|start|fill|pick up))\b", I)


_HOLDS_IT = re.compile(rf"(?<!keep )(?<!start )(?<!stop )(?<!continue )(?<!begin )(?<!avoid )(?<!resume )\b(?:takes|taking|uses|using|(?:is|now|currently|been|patient|pt) on)\s+(?:(?!(?:no|not|neither|without|zero)\b)\w+\s+)?(?P<meds>{_MEDS})", I)
_NOT_NOW_TAKEN = re.compile(r"\b(?:neither|nor|was taking|were taking|was on|used to|last year|in the past|years? ago|formerly|previously)\b", I)


# Read from left to right: the last of these words before a medicine says whether he takes it now ("His PCP stopped lisinopril and started losartan.")
_TURN = re.compile(r"<(?P<m>\d+)>|(?P<no>\b(?:no|not|never|none|nor|neither|without|stopp?\w*|quit|off|denie[sd]|denying|refuses|was on|were on|was taking|used to|previously|formerly|instead of|rather than|from|replac\w+|traded|swapped|d/c'?d|dc'd|discontinued|finished|completed|ran out|out of|allerg\w*|\w+n['\u2019]t|"
                   r"gave up|came off|switch\w*|changed)\b)|(?P<yes>\b(?:takes?|taking|taken|uses|using|on|now|started|starts|began|added|gets?|getting|given|gave|gives|injects?|wears|prescribed|treated with|new (?:meds?|medicines?|medications?)|only|endorses|except|chronic|recently|increased|doubled|raised)\b)|(?P<then>\b(?:to|for|by|with)\b)", I)
_TURNED = re.compile(r"\b(?:switch\w*|chang\w*|went|gone|traded|swapped|replaced)\b|^\W*<\d+>\s*$", I)
_NOT_JUST_NOW = re.compile(r"(?:\b(?:not|no longer|never|denies|denied|stopped|quit|avoids?|refuses)|n['\u2019]t)\b(?:(?!\b(?:but|because|since|except|and|now)\b)[^,;<])*$", I)
_STILL = re.compile(r"<\d+>(?:[,:]? (?:since|for (?:years|many|\d+|a few|several|two|three|four|five|ten)|yes|use|usage|was (?:started|added)|replaced|helps?)\b)|<\d+>(?:(?! (?:not|never|no longer) )[^<])*\b(?:he|she|and) (?:takes|uses) (?:it|that|them)\b", I)
_AND_OVER = re.compile(r"\band (?:then )?(?:stopped|quit|finished)\b|,? (?:finished|stopped|ended) (?:it )?(?:last|in|a)\b|\b(?:told to|is to take|pregnancy)\b|\b(?:gave|given|gets|prescribed|starts)\b.*\b(?:today|tonight|in the office)\b|\bnever (?:took|used|filled|started)\b|\b(?:gave|given|prescribed)\b.* in (?:19|20)\d\d\b", I)


def _counts(t: str, no: bool = False) -> set[int]:
    """The numbers of the medicines he takes now, in a sentence with <n> in place of each. no: instead those that every mention denies."""
    now, out, denied = None, set(), set()
    for m in _TURN.finditer(t):
        if m["m"]:
            if now or now is None and _STILL.match(t, m.start()):
                out.add(int(m["m"]))
            elif now is False:
                denied.add(int(m["m"]))
        elif m["no"]:
            now = False
        elif not _NOT_JUST_NOW.search(t[:m.start()]) and (m["yes"] or _TURNED.search(t[:m.start()])):
            now = True
    return denied - out if no else out


class Statement(NamedTuple):
    kind: str                  # takes | again | off | none | named
    meds: tuple                # ((name as said, its one name, its own eye, its own directions), ...)
    said: str                  # the sentence
    eye: str = ""              # OD | OS | OU | "" nobody said
    often: str = ""            # "twice a day"
    tail: str = ""             # everything said behind the medicine, for the list's directions
    ran_out: bool = False
    was: tuple | None = None   # the statement itself, when a sentence further on makes it doubtful: nothing to ask when the list agrees with it
    after_plan: bool = False
    rest: str = ""             # what was dictated behind "plan", and every other sentence that goes on with his drops: against "Take off the list"


def _one_name(n: str) -> str:
    n = " ".join(n.lower().replace("\u2019", "'").split())
    return next((NAMES[x] for x in (" ".join(n.replace("-", " ").split()), n, " ".join(re.sub(r"[/-]", " ", n).split())) if x in NAMES), n)


def _sides(words: str) -> str:
    found = sr.sides(words)
    return "OU" if {"OD", "OS"} <= found or re.search(r"\b(?:both|each|ou)\b", words, I) else next(iter(found & {"OD", "OS"}), "")


def _tokens(s: str) -> tuple[str, list[tuple[str, str]]]:
    meds = []

    def one(m):
        meds.append((" ".join(m["name"].split()), _one_name(m["n"]), "", ""))
        return f"<{len(meds) - 1}>"

    def own(m):      # "tamsulosin 0.4 mg daily, metoprolol 50 mg twice a day, aspirin": each with its own
        i = int(m[1])
        meds[i] = (*meds[i][:2], _sides(e[0]) if (e := re.search(rf"(?:^|\s){_EYE}(?!\w)", m[2], I)) else "", re.sub(rf"(?:^|,?\s+){_EYE}(?!\w)", "", m[2], flags=I).strip(" ,"))
        return f"<{i}>"
    return _OWN.sub(own, MED.sub(one, s)), meds


def _form(s: str) -> Statement | None:
    """One clause that is one of the forms, every word of it known."""
    t, meds = _tokens(s)
    t = " ".join(t.replace("\u2019", "'").split())
    if NONE.fullmatch(t):
        return Statement("none", (), s)
    if not meds:
        if right := _misspelled(s):
            return right
        if not _ODD.search(t) and (m := _UNKNOWN.fullmatch(t)) and (m["tail"] or re.search(rf"\btakes\b|\bcalled\b|{_AMOUNT}", t, I)) and _odd_word(m["x"]):
            return Statement("named", ((m["x"], m["x"].lower(), "", ""),), s, tail="unknown")
        return _loose(t, (), s)
    if LOOSE[0].fullmatch(t):          # "He did not use timolol this morning" is one missed dose
        return _loose(t, tuple(meds), s)
    if m := OFF_LIST.fullmatch(t):
        return Statement("off", tuple(meds[int(n)] for n in re.findall(r"<(\d+)>", m["meds"] or m["also"] or m["third"])), s)
    if _ODD.search(re.sub(r"\b(?:in|since|last|this) may\b|\bdenies (?=(?:taking|using|being on)\b)|\bas we (?:asked|instructed|advised|told|directed)\b|\bmaybe (?=\w+ times?\b)", " ", t, flags=I)):
        return None
    t = re.sub(r"\bmaybe (?=\w+ times?\b)", "", t, flags=I)
    t2 = _ONLY_SO.sub("", t)
    for kind, forms in (("off", OFF), ("again", _AGAIN), ("takes", [*TAKES, ON_LIST])):
        for p in forms:
            for x in dict.fromkeys((t2, t)):
                if not (m := p.fullmatch(x)):
                    continue
                g = m.groupdict()
                if kind == "off" and not _NOT_SO.search(x[:m.start("meds")] or x):
                    continue
                named = tuple(meds[int(n)] for n in re.findall(r"<(\d+)>", m["meds"]))
                tail = m["tail"].strip(" ,")
                eye = [_sides(v) for k, v in g.items() if k.endswith("eye") and v] or ([_sides(e[0])] if (e := re.search(rf"(?:^|\s){_EYE}(?!\w)", tail, I)) else [])
                often = " ".join(v for k, v in g.items() if k.endswith("often") and v)
                if len(set(eye)) > 1:
                    return None
                verb = x[:m.start("meds")]
                bought = kind == "off" and re.search(r"\b(?:fill\w*|pick\w* up|get|got|gotten|start\w*)\b", verb, I)      # nothing new was fetched: whether he uses what he has was not said
                if bought and re.search(r"\b(?:last|this) ", tail, I):
                    return Statement("named", named, s)
                return Statement(kind, named, s, eye[0] if eye else "", often, tail, bool(bought or re.search(r"\bout of\b", verb, I)))
    return None


def _loose(t: str, meds: tuple, s: str) -> Statement | None:
    n = next((i for i, p in enumerate(LOOSE) if p.fullmatch(t)), None)
    if n is None or _ODD_NAMED.search(t):
        return None
    return Statement("named", meds, s, tail="how well" if n < 3 else "")      # how well he keeps to it: nothing on the list is wrong, so nobody is sent to check it


@lru_cache(4096)
def _misspelled(s: str) -> Statement | None:
    """"He stopped latanaprost.": the sentence is understood once the name is spelled right (spelling.py). It is quoted with the medicine that was surely meant, never a button."""
    from . import spelling
    if not re.search(r"\b(?:tak\w+|us(?:es|ed|ing)|on|off|stopp\w*|quit|out of)\b", s, I):
        return None
    for w in re.findall(r"[A-Za-z]{5,}", s):
        names, sure = spelling.meant(w)
        if sure and MED.fullmatch(names[0]):
            f = _form(re.sub(rf"\b{w}\b", names[0], s))
            return Statement("named", f.meds, s, tail="spelled" if f.kind in ("takes", "again") else "wide") if f and f.kind in ("off", "takes", "again", "named") and f.tail not in ("cancel", "whose") else None
    return None


def _odd_word(x: str) -> bool:
    """No ordinary English word and none of ours: "Zyxadrine", not "walks", "Medicare", "vacation"."""
    from . import own_words
    return all(not own_words._is_word(w, own_words._ordinary()) and not own_words._is_word(w, own_words._common()) for w in x.lower().split() if w != "and")


def _patient(before: list[str], s: str, sex: str | None) -> bool | None:
    """Is "he" the patient? False: the other sex than the chart's, or the other one of two people. None: a relative of that sex was spoken of just before, so nobody can say."""
    who = re.match(r"\W*(he|she)\b", s, I)
    if not who:
        kin = before and re.match(rf"\W*(?:(?:the|his|her|patient['\u2019]s) )?{_KIN}\b(?!['\u2019]?s? (?:doctor|physician))", before[-1], I)
        return None if kin and not re.match(rf"\W*(?:{_WHO}|{_DOC}|\w+ ?\w* ?(?:meds?|medications?)|(?:meds?|medications?))\b", s, I) else True
    man = who[1].lower() == "he"
    if sex in ("M", "F") and man != (sex == "M"):
        return False
    kin = [k.lower() for x in before[-3:] for k in re.findall(rf"\b({_KIN})\b(?! (?:doctor|medicine|practice))", x, I)]
    return None if any(k not in (_FEMALE if man else _MALE) for k in kin) else True


def _plain(text: str) -> str:
    text = re.sub(r"(?:\b(?:mrs?|ms|miss)\b\.? )?\[PATIENT\]", "The patient", text, flags=I)
    if ";" in text:      # "She takes metoprolol 25 mg twice a day; warfarin 5 mg daily; and calcium."
        text = re.sub(rf"(\b(?:takes|taking|on|uses|using)\b[^.\n]{{1,400}})", lambda m: re.sub(rf";(?=\s*(?:and\s+)?{MED.pattern.replace('?P<name>', '?:').replace('?P<n>', '?:')})", ",", m[1], flags=I), text, flags=I)
    return _LISTED.sub(_as_one, text) if _LISTED.search(text) else text


_NUMBER = re.compile(r"^[ \t]*(?:\d{1,2}[.)]|[-*\u2022])[ \t]+")


def _as_one(m) -> str:
    """"Medications:" and one medicine on each line, or behind semicolons, is one sentence. A line with a remark ("lisinopril (stopped in May)") is one of its own."""
    items, alone, rest = [], [], m[2]
    for x in re.split(r"[;|\n]", m[2]):
        if x.strip(" -*\u2022.\t") and not MED.search(x):
            break
        rest = rest[len(x) + 1:]
        x = re.sub(r"\s*\((?:[^()]*\b(?:filled|refilled|since|for|as needed|prn|per)\b[^()]*)\)\s*$", "", _NUMBER.sub("", x)).strip(" -*\u2022\t.,")
        (alone if re.search(r"\(.*[a-z]{3}.*\)\s*$", x) and _NOT_SO.search(x) else items).append(x)
    items, alone = [x for x in items if x], [x for x in alone if x]
    return f"{m[1]}: {', '.join(items)}.\n" * bool(items) + "".join(f"{x}.\n" for x in alone) + rest if items or alone else m[0]


def read(text: str, sex: str | None = None) -> tuple[Statement, ...]:
    """The sentences told to the assistant stand behind the whole dictation, but they belong to no plan (told.Said)."""
    at, text = getattr(text, "dictated", None), str(text or "")
    first = _plain(text if at is None else text[:at])
    return _read(first if at is None else first + _plain(text[at:]), sex, None if at is None else len(first))


@lru_cache(64)
def _read(text: str, sex: str | None, pressed: int | None) -> tuple[Statement, ...]:
    if not MED.search(text) and not (_QUICK.search(text) and re.search(r"\b(?:drops?|doses?|meds|medicines?|medications?|takes|taking|is on|stopp?\w*|quit|out of|uses|using)\b", text, I)):
        return ()
    said: list[str] = []
    told = None           # where the told sentences begin
    for a, b in sr.sentences(text):
        x = " ".join(text[a:b].split())
        told = len(said) if told is None and pressed is not None and a >= pressed else told
        if said and len(said) != told and re.search(r"\b(?:dr|mrs?|ms)\.$", said[-1], I):      # "Dr. Lee" is one sentence
            said[-1] += f" {x}"
        else:
            said.append(x)
    told = len(said) if told is None else told
    out: list[tuple[int, Statement]] = []
    plan, at = False, len(said)          # at = the sentence in which the plan begins
    for i, raw in enumerate(said):
        plan, head = plan and i != told, None if i >= told else _PLAN.search(raw)
        if head and not plan:
            first, rest = raw[:head.start()], raw[head.start():]
            _sentence(out, i, first, said, sex, False)
            plan, at = True, min(at, i)
            _sentence(out, i, re.sub(r"^\W*(?:the |my )?\w+(?: and plan)?\W*", "", rest), said, sex, True)
        elif re.match(r"\W*(?:hpi|history|subjective|interval history|medications?|meds)\s*:", raw, I):
            plan = False
            _sentence(out, i, raw, said, sex, False)
        else:
            _sentence(out, i, raw, said, sex, plan)
    behind = " ".join(x[h.start():] if k == at and (h := _PLAN.search(x)) else x for k, x in enumerate(said) if at <= k < told)
    return tuple(_settled(out, said, [k for k in range(len(said)) if k < at or k >= told], behind))


def _held(t: str, meds) -> tuple:
    """The medicines of the clauses that plainly say "takes" them, in a sentence nobody understands as a whole ("Denies Flomax use, takes finasteride."). They are quoted, and they count."""
    out = []
    for x in re.split(r"[,;]\s+|\s+(?:but|because|so)\s+", t):
        if m := _HOLDS_IT.search(x):
            if not (_ODD_NAMED.search(x) or _NOT_SO.search(x[:m.start("meds")]) or _HIS_KIN.search(t) or _NOT_TOLD.search(t) or _NOT_NOW_TAKEN.search(t) or re.search(r"\ballerg|\bsurgery\b.{0,20}$", x[:m.start("meds")], I)):
                out += [meds[int(n)] for n in re.findall(r"<(\d+)>", m["meds"])]
    return tuple(dict.fromkeys(out))


def _sentence(out: list, i: int, raw: str, said: list[str], sex, plan: bool) -> None:
    s = raw.strip(" ,;")
    if not s or s.endswith("?") or len(s) > 400 or not _QUICK.search(s) and not MED.search(s):
        return
    s = _LEAD.sub("", _SAYS_TAKING.sub(r"\1 ", s.rstrip(" .!")))
    guess = False
    if m := _REPORT.match(s):
        man, kin = m["who"].lower() == "he", m["kin"].lower()
        if not (m["who"].lower() == "the patient" or kin in (_FEMALE if man else _MALE)):
            return
        s, before, guess = s[m.end():], [], m["verb"].lower() in ("thinks", "believes")
    else:
        before = said[:i]
    mine = _patient(before, s, sex)
    if mine is False:
        return
    parts = [p for p in _SPLIT.split(s) if p.strip()]
    whole = _form(s)
    if whole and whole.kind != "named" or len(parts) == 1:
        found = [whole] if whole else []
    else:
        who = re.match(rf"\W*({_WHO})\b", s, I)
        found = [_form(p if re.match(rf"(?:{_WHO})\b", p, I) or not who else f"{who[1]} {p}") for p in parts]
        found = [f and f._replace(said=s) for f in found]
        if _ODD.search(re.sub(r"\b(?:in|since|last|this) may\b", " ", s, flags=I)) or _HIS_KIN.search(s):
            found = []
        elif None in found[1:] or found[0] is None and MED.search(parts[0]):      # one half of it was not understood: the whole sentence is only quoted
            found = []
        found = [f for f in found if f]
        if not found and whole:
            found = [whole]
    if not found:
        t, meds = _tokens(s)
        t = " ".join(t.replace("\u2019", "'").split())
        if f := _loose(t, tuple(meds), s):
            found = [f]
        elif meds and _BEGINS.match(t) and not _ODD.search(t) and not _HIS_KIN.search(t):
            found = [Statement("named", tuple(meds), s)]
        elif any(m[1] != "artificial tears" for m in meds) and not plan and _SPOKEN.search(t) and not _ODD_NAMED.search(t) and not _HIS_KIN.search(t) and not _ORDERS.match(t) and not _NOT_TOLD.search(t):      # any other sentence about a medicine: quoted, if it says more than the list
            found = [Statement("named", tuple(meds), s, tail="wide")]
        elif len({m[1] for m in meds}) > 1 and not plan and _IN_PLACE.search(t) and not _NOT_YET.search(t) and not _HIS_KIN.search(t) and not _ORDERS.match(t) and not re.search(r"\ballerg", t, I):
            found = [Statement("named", tuple(meds), s, tail="wide")]
        elif any(m[1] != "artificial tears" for m in meds) and not plan and _SPOKEN_TOO.fullmatch(t) and not _ODD_NAMED.search(t) and (not _HIS_KIN.search(t) or re.match(rf"\W*(?:his|her) {_KIN} gives (?:him|her) ", t, I)) and not _ORDERS.match(t) and not _NOT_TOLD.search(t):
            found = [Statement("named", tuple(meds), s, tail="wide")]
        elif not plan and not meds and said[:i] and _OF_IT.fullmatch(t) and not _NOT_YET.search(t) and not any(k == i - 1 and f.tail != "wide" for k, f in out) and len(it := _tokens(said[i - 1])[1]) == 1 and not _HIS_KIN.search(said[i - 1]):      # "Latanoprost was started last visit. She never used it."
            out[:] = [(k, f) for k, f in out if k != i - 1]
            found = [Statement("named", tuple(it), f"{said[i - 1].rstrip(' .')}. {s}", tail="wide")]
        elif not plan and meds and (held := _held(t, meds)):
            found = [Statement("named", held, s, tail="wide")]
    if plan:      # behind the plan a sentence with directions is an instruction: only what plainly tells of a medicine he has anyway is quoted
        found = [f._replace(kind="named", tail=("gone" if f.kind == "off" else "so") if _DID.match(f.said) else "plan") for f in found if f.kind == "takes" and (_HAS.match(f.said) or not f.often and not f.eye) or f.kind == "named" and _HAS.match(f.said) or f.kind != "takes" and _DID.match(f.said)]
    if guess:
        found = [f._replace(kind="named", said=raw.strip(" ,;.")) for f in found if f.meds]
    if mine is None:
        found = [f._replace(kind="named", tail="whose") for f in found if f.meds]
    out += [(i, f._replace(after_plan=plan)) for f in found]


# said further on, and it may still be about the medicine: how it is used, a side alone, a correction. _ELSE: what is used, stopped or started and is no medicine
_FAR = re.compile(rf"\b(?:start\w*|restart\w*|again|resum\w*|back on|back to|stopp?\w*|quit|tak(?:es?|en|ing)|took|us(?:es?|ed|ing)|instead|switch\w*|still|though|only|just|complian\w*|adheren\w*|drops?|gtts?|bottles?|doses?|pills?|tablets?|medic\w*|meds|mean|meant|wrong)\b|^\W*(?:in |on )?(?:the )?(?:left|right|both|od|os|ou)(?: eyes?)?\W*$|{_CANCEL.pattern}", I)
# "Pressure 14, compliance good since July.": a finding, and he uses his drops again. "IOP 24 off drops" is not
_BACK_ON = re.compile(r"\b(?:return\w* to|back (?:on|to)|got back|resum\w*|refill\w*|(?<!non-)(?<!non)(?<!poor )(?<!poorly )(?:complian\w*|adheren\w*|reliabl\w*)|taking everything|as prescribed|(?<!off )(?<!without )(?<!stopped )(?<!off all )(?<!off his )(?<!off her )(?:on|with|all|both|present|current|his|her|tolerated) (?:\w+ ){0,2}(?:treatment|therapy|medications?|meds|drops|gtts|bottles?|regimen|routine)|a fill on)\b", I)
_ELSE = re.compile(r"\b(?:(?:still |only |just )?(?:us\w+|takes?|took|taking|start\w*|stopp?\w*|quit|tak\w+)) (?:(?:to |a|an|the|his|her|some|warm|daily|reading|over[- ]the[- ]counter|artificial) )*(?:smok\w*|drink\w*|driving|work\w*|cpap|compress\w*|contacts?|contact lens\w*|glasses|readers|computers?|screens?|walker|cane|wheelchair|tears|"
                   r"vitamins?|alcohol|tobacco|cigarettes|vap\w+|insulin|magnifier|lid scrubs?|notes?|care)\b|\bused to (?:smoke|work|drive|play|be a)\b|\b(?:took|takes) (?:a )?(?:fall|photos?|bus|nap)\b|\bstill (?:has|sees|works|drives|reads|smokes|plays|lives|wears|working|driving|smoking)\b", I)


_MEANT = re.compile(r"\b(?:it|it['\u2019]s|that|this|the one|above|(?:should|to) (?:say|read|be)|these days|for the record|rather|instead|changed to|switched to|replaced (?:by|with)|in favor of)\b", I)
_SOME_ORDER = re.compile(r"\W*(?:letter|work note|order|refer|referral|schedule|return in|see (?:him|her) (?:back|in)|tell the|remind me|book)\b(?!.*\b(?:drops?|meds|medic\w*|treatment)\b)", I)


def _elsewhere(x: str) -> bool:
    """Surely about something else than the medicine named two or more sentences before it."""
    return not re.search(r"\w", x) or bool(_NOTHING.match(x) or _NO_SIGN.fullmatch(x) or _TOPIC.match(x) or _REASONS.fullmatch(x) or _ELSE.search(x) or _SOME_ORDER.match(x) or not _TURNS.search(x) and _SIGNS.search(x))


def _calm(i: int, found, said: list[str], names: list[frozenset], mine: frozenset) -> bool:
    """Is the sentence behind statement i surely about something else?"""
    after = said[i + 1] if i + 1 < len(said) else ""
    if not re.search(r"\w", after):
        return True
    if _NOTHING.match(after) or _NO_SIGN.fullmatch(after) and not MED.search(after):
        return True
    if _BACK.search(after) or re.search(r"\binstead\b|\bi mean\b|\bmake that\b", after, I):
        return False
    if _REASONS.fullmatch(after):
        return True
    if _IT.search(after) and _TREATS.search(after) or names[i + 1] & mine and not any(k == i + 1 and g.kind != "named" for k, g in found):
        return False
    if not names[i + 1] and not _TURNS.search(after) and _SIGNS.search(after):
        return True
    return bool(_TOPIC.match(after)) or any(k == i + 1 and g.tail not in ("wide", "whose") and g.meds for k, g in found)


def _settled(found: list[tuple[int, Statement]], said: list[str], talk: list[int], behind: str) -> list[Statement]:
    """What is taken back, said again in another way, or goes on in the next sentence is only quoted. talk: the sentences that are not the plan; behind: the plan's words."""
    if len(found) > 300:                      # no visit: every sentence is compared with every other one, so this would take seconds. Quoted and counted, no button
        return list(dict.fromkeys(f if f.kind == "named" else f._replace(kind="named", tail="doubt") for _, f in found))
    out, plain = [], [f for _, f in found]
    names = [frozenset(_one_name(m["n"]) for m in MED.finditer(x)) for x in said] if found else []
    goes = " ".join(x for k, x in enumerate(said) if k in talk and _GO_ON.search(x))
    at: dict[int, list[Statement]] = {}
    for k, g in found:
        at.setdefault(k, []).append(g)
    for (i, f), was in zip(found, plain):
        after, mine, doubt = said[i + 1] if i + 1 < len(said) else "", frozenset(k[1] for k in f.meds), ""
        if f.kind == "none" or f.tail == "whose":
            doubt = after if _BACK.search(after) and f.kind == "none" else ""
        elif i in talk and f.kind != "named" and not _calm(i, found, said, names, mine) or (f.kind == "named" or i not in talk) and _BACK.search(after) and not _NOTHING.match(after) and not _NO_SIGN.fullmatch(after):
            doubt = after
        elif f.kind != "named":
            for j in talk if i in talk else range(len(said)):
                if j == i:          # "He stopped Xalatan and started generic latanoprost."
                    if any(g.kind not in (f.kind, "named") and any(_holds(x) & _holds(y) for x in g.meds for y in f.meds) for g in at[i]):
                        doubt = f.said
                        break
                    continue
                if names[j] & mine and not any(g.kind == f.kind and g.eye == f.eye and g.often == f.often for g in at.get(j, ())):
                    doubt = said[j]
                    break
                if j > i and i in talk and j in talk and f.kind == "off" and _BACK_ON.search(said[j]) and not re.search(r"\b(?:off|without|stopp\w*|not|never|no|fields?)\b", said[j], I):
                    doubt = said[j]
                    break
                if j > i and names[j] and not names[j] & mine and _MEANT.search(said[j]) and not re.match(rf"\W*{_WHO} ", said[j], I) and not _ORDERS.match(said[j]):      # "Per his wife it was timolol."
                    doubt = said[j]
                    break
                if j > i + 1 and i in talk and j in talk and not (names[j] or _elsewhere(said[j]) or at.get(j)):
                    doubt = said[j]
                    break
                # "Vision 20/40. He stopped it last week.", "Sorry, that is terazosin.": far behind it, but about it
                if j > i + 1 and (not names[j] and _FAR.search(_ELSE.sub(" ", said[j])) and (not _TOPIC.match(said[j]) or _CANCEL.search(said[j])) and not any(g.meds for g in at.get(j, ())) or _IT.search(said[j]) and _TREATS.search(said[j]) and not any(names[i + 1:j + 1]) or _BACK.search(said[j]) and names[j]):
                    doubt = said[j]
                    break
        first, then = (doubt, f.said) if doubt and doubt in said[:i] else (f.said, doubt)       # in the order they were said: both halves are one line then
        quoted = f.said if not doubt or doubt in f.said else f"{first.rstrip(' .')}. {then.rstrip(' .')}"
        f = f._replace(rest=f"{behind} {goes}".strip())
        if doubt:
            off = bool(_BACK.search(doubt) or _CANCEL.search(doubt))
            more = tuple((" ".join(m["name"].split()), _one_name(m["n"]), "", "") for m in MED.finditer(doubt) if _one_name(m["n"]) not in mine) if off else ()
            gone = off and (more or _CANCEL.search(doubt) or _OF_USE.search(doubt) or _HIS_KIN.search(doubt) or re.search(r"\b(?:that|this|it|him|her|last)\b", doubt, I) or len(re.findall(r"\w+", doubt)) < 3)
            f = f._replace(kind="named", said=quoted, tail="cancel" if gone else "doubt", meds=f.meds + more, was=was if doubt != after else None)
        out.append(f)
    seen, once = set(), []
    for f in out:
        key = (f.kind, f.meds, f.said)
        if key not in seen:
            seen.add(key)
            once.append(f)
    return once


# ---------- against the list ----------
def one_name(line: str) -> frozenset:
    """The medicines of a line of the list, whatever it calls them: "Flomax 0.4 mg" is tamsulosin."""
    return frozenset(x for m in MED.finditer(line or "") for x in _one_name(m["n"]).split(" + ")) or frozenset(med_list.drugs(line or ""))


def _holds(meds) -> frozenset:
    return frozenset(meds[1].split(" + "))


EYES = {"OD": "right eye", "OS": "left eye", "OU": "both eyes"}


def line_label(r: dict) -> str:
    return r["name"] + (f", {EYES[r['eye']]}" if r.get("eye") in EYES else "")


# Where it goes. A tablet is never the listed eye drop of the same name, and "od" beside a tablet is "once a day".
_BY = (("mouth", re.compile(r"\b(?:mg|milligrams?|mcg|tablets?|tabs?|pills?|capsules?|caps?|oral|by mouth|p\.?o\.?)\b", I)), ("else", re.compile(r"\b(?:inhalers?|puffs?|nebuli\w+|nasal|spray|cream|skin|patch(?:es)?|lotion|shampoo|injections?|units?|flonase|mirvaso|latisse|humalog|lantus)\b", I)),
       ("eye", re.compile(r"%|\b(?:percent|drops?|gtts?|ointment|eye)\b", I)))
_EYE_BRANDS = re.compile(r"\b(?:restasis|cequa|vevye|verkazia|klarity|timoptic|istalol|betimol|acular|acuvail|ocuflox|ciloxan|tobrex|tobradex|maxitrol|maxidex|zirgan|azasite|ilotycin|voltaren ophthalmic|alphagan|lumify)\b", I)
_MOUTH_BRANDS = re.compile(r"\b(?:sandimmune|neoral|gengraf|cipro|medrol|decadron|zovirax|zithromax|z-?pak)\b", I)
_MANY_WAYS = frozenset("cyclosporine dexamethasone ketorolac ciprofloxacin tobramycin gentamicin erythromycin azithromycin diclofenac acyclovir ganciclovir hydrocortisone ofloxacin levofloxacin tacrolimus sulfacetamide polymyxin neomycin cromolyn azelastine epinephrine".split())
# brands that share a substance and are still another product. The first ones are never the generic either
_NEVER, _EACH = ("lumify", "latisse", "mirvaso"), ("systane", "refresh", "soothe", "theratears", "genteal", "blink", "optive", "retaine", "ivizia", "hylo", "lantus", "humalog", "novolog", "basaglar", "tresiba", "levemir", "toujeo", "restasis", "cequa", "vevye", "verkazia")


def _route(name: str, key: frozenset, eye: str = "", said: str = "") -> str:
    form = re.search(rf"(?:oral )?{re.escape(name)}(?:\s+{_FORM})?", said, I)
    words = f"{form[0] if form else name}"
    if _EYE_BRANDS.search(words):
        return "eye"
    for way, p in _BY:
        if p.search(words):
            return way
    if _MOUTH_BRANDS.search(words):
        return "mouth"
    if re.search(r"\bsteroids? for (?:(?:his|her|the|an?|acute|right|left) )*(?:iritis|anterior uveitis)\b", said, I) and not re.search(r"\b(?:oral|systemic|iv|po|pills?|tablets?|by mouth)\b", said, I):      # that is treated with drops: the listed prednisolone is meant
        return "eye"
    return "eye" if eye in EYES or key & _EYE_ONLY or key == {"artificial tears"} else ""


def _is_drop(med, said: str = "") -> bool:
    """Put into an eye: then the line needs its eye."""
    key = _holds(med)
    return _route(med[0], key, said=said) == "eye"


def _eyeable(med, said: str) -> bool:
    way, key = _route(med[0], _holds(med), said=said), _holds(med)
    return way == "eye" or not way and (bool(key & _MANY_WAYS) or "?" in key)


def _other_product(a: str, b: str) -> bool:
    a, b = (x.lower().replace("insulin glargine", "lantus").replace("insulin lispro", "humalog") for x in (a, b))
    x, y = ({w for w in (*_NEVER, *_EACH) if w in n} for n in (a, b))
    return x != y and (bool((x | y) & {*_NEVER}) or bool(x and y))


# short courses: "was put on prednisone last month" says nothing about today
_COURSE = re.compile(r"\b(?:prednisone|methylprednisolone|prednisolone|dexamethasone|medrol|steroids?|antibiotics?|\w*(?:cillin|mycin|floxacin|cycline|micin)|cef\w+|ceph\w+|keflex|bactrim|sulfamethoxazole|valacyclovir|acyclovir|famciclovir|paxlovid|tamiflu|oseltamivir|morphine|oxycodone|hydrocodone|tramadol|fluconazole)\b", I)
_BEGAN = re.compile(r"\b(?:started|put on|placed on|began|begun|prescribed|added|gave|given)\b|\bput (?:him|her)\b", I)
_SPELL = re.compile(rf"\bfor {_ABOUT}{_NUM} (?:days?|weeks?|months?)\b", I)
_LONG_AGO = re.compile(rf"\bchildhood\b|\b(?:in|last) (?:{_WHEN}|year)\b", I)


def _history(f: Statement, med) -> bool:
    """Told as a thing of the past, or as a short course: whether he takes it today was not said."""
    began, name = bool(_BEGAN.search(f.said)), f"{med[0]} {med[1]}"
    if re.search(r"\bchildhood\b", f.tail, I) or not began and re.search(rf"(?:^|\s)in {_WHEN}", re.sub(rf"\bsince .*", "", f.tail, flags=I), I):
        return True
    now = re.search(r"\bbeen (?:on|taking|using)\b", f.said, I)
    return bool(_COURSE.search(name) and not now and (began or _SPELL.search(f.tail))) or began and bool(_SPELL.search(f.tail)) and not now


_EYE_ONLY = set("""latanoprost latanoprostene bimatoprost travoprost tafluprost timolol levobunolol carteolol betaxolol metipranolol brimonidine apraclonidine dorzolamide brinzolamide netarsudil pilocarpine prednisolone loteprednol difluprednate
    fluorometholone lifitegrast visine naphazoline tetrahydrozoline olopatadine ketotifen moxifloxacin ofloxacin besifloxacin gatifloxacin bromfenac nepafenac trifluridine atropine cyclopentolate""".split()) | {"artificial tears", "naphazoline and pheniramine"}


def _up(s: str) -> str:
    return s[:1].upper() + s[1:]


def _id(kind: str, about: str, said: str) -> str:
    return hashlib.sha1(f"{kind}|{about}|{' '.join(said.lower().split())}".encode()).hexdigest()[:12]


_GOES_ON = re.compile(_GO_ON.pattern + r"|\b(?:it|them|drops?|meds|medications?|medicines?|compliance|complian\w*|adheren\w*|regimen|everything|ran out)\b", I)


_CURRENT = re.compile(r"\b(?:continue|cont|resume|refill|keep|stay on|go on with|back on|same|no changes? (?:to|in))\b(?: with)?(?: (?:all|current|the|his|her|same|present|existing|of|glaucoma|pressure|eye|topical))* (?:drops?|gtts?|medications?|medicines?|meds|regimen|treatment|therapy)\b", I)
_NOT_AGAIN = re.compile(r"\b(?:stop\w*|hold\w*|off|not|no|never|dis?continue\w*|d/c|instead|if|unless|until|consider\w*|may|might|could|would|whether|allerg\w*|intoleran\w*|side effects?|replac\w*|switch\w*|except\w*|but|minus|without|avoid\w*|only|alone|out|holiday|other than|apart|later|as (?:he|she)|(?:in|after|for) \w+ (?:days?|weeks?|months?))\b", I)


# kinds of drops as a plan names them
_KINDS = [(re.compile(p, I), frozenset(k.split())) for p, k in (
    (r"\b(?:prostaglandins?|pga|night(?:time)? drops?|evening (?:drops?|bottle)|bedtime drops?)\b", "latanoprost latanoprostene bimatoprost travoprost tafluprost"),
    (r"\b(?:beta[- ]?blockers?|bb)\b", "timolol levobunolol carteolol betaxolol metipranolol"), (r"\b(?:alpha[- ]?agonists?)\b", "brimonidine apraclonidine"), (r"\b(?:cai|carbonic anhydrase inhibitors?)\b", "dorzolamide brinzolamide acetazolamide methazolamide"),
    (r"\b(?:steroids?|steroid drops?|taper)\b", "prednisolone loteprednol difluprednate fluorometholone dexamethasone"))]


def _parts(plan: str) -> list[str]:
    return [x.strip() for x in re.split(r"(?<=[.;])\s+|\n+", plan) if x.strip()]


def _plan_says(key: frozenset, plan: str) -> list[str]:
    """The sentences of the plan that name it, or its kind ("the prostaglandin", "the beta blocker")."""
    return [x for x in _parts(plan) if any(key & frozenset((one := _one_name(m["n"])).split(" + ")) or key & CLASSES.get(one, frozenset()) for m in MED.finditer(x)) or any(key & k and w.search(x) for w, k in _KINDS)]


def _goes_on_again(r: dict, plan: str) -> str:
    """The sentence of the plan that goes on with a line he had said he does not use: "Restart latanoprost.", "Continue current drops."."""
    drop = r.get("eye") in EYES
    says = _plan_says(one_name(r["name"]), plan)
    if any(_NOT_AGAIN.search(re.sub(r"\bno changes?\b", "", x, flags=I)) for x in says):      # "Continue all drops; hold latanoprost."
        return ""
    for x in [*says, *(x for x in _parts(plan) if drop and _CURRENT.search(x))]:
        if _NOT_AGAIN.search(re.sub(r"\bno changes?\b", "", x, flags=I)) or (side := _sides(x)) and side != "OU" and side != r["eye"]:
            continue
        if _GO_ON.search(x) or re.search(r"\bno changes?\b|\b(?:back on|again)\b", x, I) or x in says and re.match(rf"\W*(?:plan:? )?(?:(?:refill|use|start|take|begin)\b|{MED.pattern}\W*(?:$|{_OFTEN}|{_EYE}|\d+ drops?))", x, I):
            return x
    return ""


# what a plan says that touches no medicine he has; every other sentence may go on with it ("Stay the course.", "Same."), and then "Take off the list" is not offered
_ELSEWHERE = re.compile(rf"\W*(?:(?:plan|and|will|we will|also|today|assessment)\W+)*(?:observe|observation|monitor|return\w*|rtc|follow[- ]?up|f/?u|recheck|see (?:him|her|back|in)|refer\w*|schedule|order|obtain|repeat|get|check|send|call|letter|work note|consult|discuss\w* (?:surgery|risks|cataract|options for surgery|slt|laser|diet|sugar)|"
                        r"cataract|surgery|slt|lpi|laser|yag|injection|eylea|avastin|oct|visual fields?|hvf|photos?|gonio\w*|labs?|blood|mri|ct|new glasses|glasses|update glasses|refraction|warm compress\w*|artificial tears|lid hygiene|lid scrubs?|omega|amsler|areds|sunglasses|precautions|"
                        rf"(?:stop|hold|discontinue|increase|decrease) {MED.pattern}|" r"start|add|begin|switch to|change to|prescribe|glaucoma|(?:dry eyes?|cataracts?|poag|ocular hypertension|diabet\w*|macular?)\b)", I)
_SPEAKS = re.compile(r"\b(?:eye ?drops?|scripts?|left off|nightly|dosing|doses?|supply|adheran\w*|pharmacy|authorization|brand|generic|instill\w*|help (?:him|her)|mail order|calendar|assistance|previous|prior regimen|once more|try|drops?|gtts?|meds|medications?|medicines?|regimen|treatment|therapy|same|as before|carry on|course|as prescribed|prescribed|version|bottles?|preservative|use|usage|compliance|complian\w*|adheren\w*|keep\w*|maintain\w*|remain\w*|stay|unchanged|no changes?|again|resum\w*|reinstat\w*|restart\w*|it|them|both(?! eyes)|all)\b", I)


def _surely_elsewhere(plan: str) -> bool:
    return all(_ELSEWHERE.match(x) and not _SPEAKS.search(x) for x in _parts(plan) if re.search(r"\w", x))


def _in_plan(key: frozenset, plan: str) -> bool:
    """Is it spoken of there, by any name and also misspelled or misheard?"""
    if _plan_says(key, plan):
        return True
    names = [n for n, one in NAMES.items() if len(n) > 5 and " " not in n and frozenset(one.split(" + ")) & key]
    return any(difflib.get_close_matches(w, names, 1, 0.75) for w in set(re.findall(r"[a-z]{5,}", plan.lower())))


def _strengths(name: str) -> set[float]:
    return {float(x.replace(",", "")) for x in re.findall(r"(\d+(?:[.,]\d+)?|\.\d+)\s*(?:%|percent|mg|mcg|milli|micro|units?|iu|g\b)", name.lower())}


def _freq(words: str) -> set[str]:
    if rare := re.search(r"\bevery other (?:day|night)\b|\bqod\b|(\b\w+) times? (?:a|per|each|every) week\b|\bonce (?:a|per|each|every) week\b|\bweekly\b|\bevery (?:\w+ )?weeks?\b", words, I):
        return {" ".join(rare[0].lower().split())}
    if many := re.search(r"\b(five|six|seven|eight|ten|twelve|5|6|7|8|10|12) times (?:a|per|each) day\b", words, I):
        return {f"f{many[1].lower()}"}
    words = re.sub(r"\bevery (?:12|twelve) hours\b|\bq12h\b|\bbd\b", "twice a day", re.sub(r"\bevery (?:8|eight) hours\b", "three times a day", re.sub(r"\bevery (?:6|six) hours\b", "four times a day", words, flags=I), flags=I), flags=I)
    words = re.sub(r"\bbefore bed\b", "at bedtime", words, flags=I)
    w = re.sub(r"\b(?:every|each|at|in the) (?:night|evening)s?\b|\ba night\b", "at bedtime", words.lower())
    w = re.sub(r"\bone time\b", "once", re.sub(r"\b(?:every|each|in the) mornings?\b", "once a day", w))
    return {x for x in sr.sig_tokens(w) if re.fullmatch(r"f\d|hs|prn|q\w+h", x)}


_DAY, _NIGHT = re.compile(r"\bmorning|\bqam\b", I), re.compile(r"\bnight|\bbedtime|\bevening|\bqhs\b|\bqpm\b|\bhs\b", I)


def _same_often(a: str, b: str) -> bool:
    if _DAY.search(a) and _NIGHT.search(a):
        a = "twice a day"
    if _DAY.search(b) and _NIGHT.search(b):
        b = "twice a day"
    x, y = _freq(a), _freq(b)
    if x and y and x | y <= {"f1", "hs"} and (_DAY.search(a) and _NIGHT.search(b) or _NIGHT.search(a) and _DAY.search(b)):
        return False
    return not x or not y or x == y or {*x, *y} <= {"f1", "hs"}


_LAPSES = re.compile(r"\b(?:ago|last|this|since|recently|now|started|years?|months?|weeks?|days)\b", I)


def _directions(f: Statement, med, day: str) -> tuple[str, str | None]:
    """Name and directions as they go on the list. "last month" means nothing next year, so such words carry their day."""
    name, sig = _up(med[0]), ""
    if len(f.meds) == 1 or med[3] or med is f.meds[-1] and (any(m[3] for m in f.meds) or re.search(_AMOUNT, med[0], I)):
        sig = re.sub(rf"(?:^|,?\s+)(?:and )?{_EYE}(?!\w)", "", med[3] or f.tail, flags=I)
        sig = re.sub(r"(?:^|(?<=\s))(?:now|currently|also|too|as well|at the moment|right now|these days)(?!\w)", "", sig, flags=I)
        sig = " ".join(_ONLY_SO.sub("", sig).split()).strip(" ,")
        if re.match(r"(?:a|per|each|every) (?:day|night|week)\b|daily\b", sig, I) and (m := re.search(rf",?\s*({_AMOUNT})$", name, I)):
            name, sig = name[:m.start()], f"{m[1]} {sig}"
        sig = re.sub(rf"^was (?=started|put)", "", sig, flags=I)
        if re.match(rf"(?:{_AGO}|(?:last|this) \w+|in {_WHEN}|recently|by {_DOC})(?!\w)", sig, I) and re.search(r"\b(?:started|began|begun|put|placed|prescribed|gave)\b", f.said, I):
            sig = f"started {sig}"      # "started last month", not "last month" alone
        if day and _LAPSES.search(re.sub(_OFTEN, "", sig, flags=I)):
            sig += f" (said {day})"
    return name[:120], sig[:200] or None


# more than "he takes what is listed"
_DIFFERENT = re.compile(r"\b(?:double\w*|increas\w*|decreas\w*|reduc\w*|rais\w*|lower\w*|dropped|sealed|unopened|dis\w+|d/?c\W?d|stopp?\w*|quit|off|out|not|never|no|only|just|once|twice|less|more|half|every|miss\w*|skip\w*|forg\w*|lost|threw|away|afford|expensive|cost\w*|switch\w*|chang\w*|ran|run|instead|cut|down|up|left|right|sometimes|when|without|aside|burn\w*|sting\w*|hates?|refus\w*|poor\w*|non\w*|\w+n['\u2019]t)\b", I)


def _years_ago(f: Statement, day: str) -> bool:
    """"He stopped latanoprost in 2015", and it is on the list all the same: somebody wrote it down since."""
    m, now = re.search(r"\b((?:19|20)\d\d)\b", f.tail), re.search(r"\b(20\d\d)$", day)
    return bool(m and now and int(m[1]) < int(now[1]) - 1)


def _od(f: Statement, med) -> str:
    m = re.search(r"(?:^|\s)(o\.?d\.?)(?![\w.])", med[3] or f.said[f.said.lower().find(med[0].lower()) + len(med[0]):] if med[0].lower() in f.said.lower() else "", I)
    return m[1] if m and "right eye" not in f.said.lower() else ""


def compare(found, active: list[dict], plan: str | None = None, prescribed=(), sure: bool = True, day: str = "") -> list[dict]:
    """One dict per line of the box. sure = False: two people may share this chart, so nothing gets a button.
    kind: add | off | use | again | named; id: stays the same while the same words stand there; said: the words; label, why: what the line says; med_id: the line it is about."""
    plan, out, agreed = plan or "", [], []
    drafted = frozenset(x for n in prescribed for x in one_name(n))

    def row(kind, about, f, **more):
        out.append({"id": _id(kind, about, f.said), "kind": kind if sure else "named", "said": f.said, "label": _up(about), "why": "", "med_id": None, "name": None, "eye": None, "sig": None, "ask_eye": False, "take_off": False, "task": True, "by": "said", "plan": " ".join(_plan_says(one_name(about), plan)) if about and more.get("by") != "plan" else "", **more})

    for f in found:
        if f.kind == "none":
            if active:
                row("named", "No medicines", f, why=f"The list holds {len(active)}: {', '.join(line_label(r) for r in active)}.")
            continue
        if f.kind == "named" and not f.meds:
            row("named", "", f, task=f.tail != "how well")
            continue
        if f.was and f.was[0] != "named" and not compare((f.was,), active):
            agreed.append(f)
            continue
        if f.tail in ("wide", "spelled") and not _DIFFERENT.search(f.said) and all(_holds(m) <= {*CLINIC} or any(_holds(m) & one_name(r["name"]) and _same_often(f.said, r.get("sig") or "") and not ((e := _sides(f.said)) and r.get("eye") in EYES and e != r["eye"]) for r in active) for m in f.meds):
            continue                            # "He does well on timolol": the list says so
        several, own = len(f.meds) > 1, any(m[2] or m[3] for m in f.meds) or bool(f.meds and re.search(_AMOUNT, f.meds[-1][0], I))
        for n, med in enumerate(f.meds):
            key, eye_said, often = _holds(med), med[2] or f.eye, med[3] or f.often
            if any(_holds(x) == key and not _other_product(x[0], med[0]) for x in f.meds[n + 1:]):      # "generic Flomax, tamsulosin"
                continue
            if several and own and med is not f.meds[-1]:
                eye_said, often = med[2:]
            if key <= CLINIC:                       # given here, or on the day of an exam
                continue
            if re.fullmatch(r"o\.?d\.?", _od(f, med), I) and not _is_drop(med, f.said):      # "aspirin 81 mg od"
                eye_said, often = "", "once a day"
            if eye_said and not _eyeable(med, f.said):
                eye_said = ""
            if key <= drafted:                      # the note prescribes it: signing puts that line on the list
                continue
            kind = CLASSES.get(med[1], frozenset())
            way = _route(med[0], key, eye_said, f.said)
            fits = [r for r in active if not way or not (w := _route(r["name"], one_name(r["name"]), r.get("eye") or "")) or w == way]
            if kind and way != "eye":               # "a beta blocker for his heart" is not the timolol drop
                fits = [r for r in fits if _route(r["name"], one_name(r["name"]), r.get("eye") or "") != "eye"]
            kin = [r for r in fits if one_name(r["name"]) & (key | kind)]
            same = [r for r in kin if one_name(r["name"]) == key and not _other_product(med[0], r["name"])]
            if eye_said and len(same) > 1:
                one = [r for r in same if r["eye"] == eye_said]
                same = one if len(one) == 1 else same

            def others(same, key=key, eye=eye_said, name=med[0]):      # "He stopped timolol" beside a listed Combigan: which bottle?
                return [r for r in fits if r not in same and (key < one_name(r["name"]) or one_name(r["name"]) == key and _other_product(name, r["name"])) and not (eye and r.get("eye") in ("OD", "OS") and eye != r["eye"])]

            if kind and kin and not same and (f.kind == "takes" or f.tail == "wide" and way == "eye" and any(_sides(f.said) in ("", r["eye"]) for r in kin)
                                              and not _DIFFERENT.search(re.sub(r"\b(?:in|of) (?:the|his|her) (?:right|left) eye\b", "", f.said, flags=I))):      # "He takes a blood thinner": Eliquis stands there
                continue
            lines = "; ".join(line_label(r) for r in same or kin)
            if f.kind == "named":
                why = "This name is not known here." if f.tail == "unknown" else "His own, or the other person's? Nobody can tell from these words." if f.tail == "whose" else f"On the list: {lines}." if lines else "Not on the list."
                if f.tail == "plan" and lines or f.tail == "gone" and not lines:
                    continue
                row("named", med[0], f, why=why, task=f.tail not in ("how well", "whose"))
                continue
            if f.kind == "takes" and not same and _history(f, med):
                row("named", med[0], f, why="Told as something from before: is it taken now?")
                continue
            if f.kind in ("takes", "again"):
                if not same and kin:
                    row("named", med[0], f, why=f"On the list: {lines}.")
                elif not same:
                    name, sig = _directions(f, med, day)
                    row("add", med[0], f, name=name, eye=eye_said or "NA", sig=sig, ask_eye=not eye_said and _is_drop(med, f.said), why="Not on the list.")
                elif len(same) > 1:
                    if any(not _same_often(often, r.get("sig") or "") for r in same):
                        row("named", med[0], f, why=f"On the list: {lines}.")
                else:
                    r = same[0]
                    a, b = _strengths(med[0]), _strengths(r["name"])
                    eye = bool(eye_said) and (r["eye"] in EYES and eye_said != r["eye"] or r["eye"] not in EYES and _is_drop(med, f.said))
                    if a and b and not a & b or others(same) and (eye or not _same_often(often, r.get("sig") or "")) or several and not own and (eye or not _same_often(often, r.get("sig") or "")):      # whose "twice a day" is it?
                        row("named", med[0], f, why=f"On the list: {line_label(r)}{', ' + r['sig'] if r.get('sig') else ''}.")
                    elif eye or not _same_often(often, r.get("sig") or ""):
                        if r.get("use_words") != f.said:
                            row("use", line_label(r), f, med_id=str(r["med_id"]), why=f"The list says {EYES.get(r['eye'], 'no eye') if eye else r['sig']}.")
                    elif r.get("use_words"):
                        row("again", line_label(r), f, med_id=str(r["med_id"]), why=f"On the line since {r['use_on']}: \u201c{r['use_words']}\u201d")
                continue
            # off
            if len(same) > 1 or others(same) or not same and kin or f.kind == "off" and _years_ago(f, day) or not same and any(one_name(r["name"]) & key for r in active):
                lines = lines or "; ".join(line_label(r) for r in active if one_name(r["name"]) & key)
                row("named", med[0], f, why=f"On the list: {lines}.")
            elif same:
                r = same[0]
                if r.get("use_words") and (r["use_words"] == f.said or r.get("use_kind") == "not using"):
                    continue
                if eye_said and r["eye"] == "OU" and eye_said != "OU":
                    row("use", line_label(r), f, med_id=str(r["med_id"]), why="The list says both eyes.")
                elif eye_said and r["eye"] in EYES and eye_said != r["eye"] and eye_said != "OU":
                    row("named", med[0], f, why=f"On the list: {lines}.")
                else:
                    row("off", line_label(r), f, med_id=str(r["med_id"]), why="On the list.", take_off=sure and not f.ran_out and _surely_elsewhere(plan) and not _GOES_ON.search(f"{plan} {f.rest}") and not _in_plan(key, f"{plan} {f.rest}"))
    # "He takes timolol. IOP 20. He stopped timolol last week.": the first half is on the list, but the other half is no news to nobody
    for f in agreed:
        more = " ".join(f.said.replace(f.was[2].rstrip(" ."), "", 1).split()).strip(" .")
        more = re.sub(rf"^{_WHO} (?:says|states|reports|tells (?:me|us)|mentions)(?: that)? ", "", more, flags=I)
        meds = [m for m in f.meds if any(_holds(m) & _holds((n["n"], _one_name(n["n"]))) for n in MED.finditer(more))] or f.meds
        if _DIFFERENT.search(more) and (_TREATS.search(more) or re.search(r"\b(?:ran|out of)\b", more, I)) and not any(more.lower() in r["said"].lower() or r["said"].lower().rstrip(" .") in more.lower() for r in out):
            for m in meds:
                if not _holds(m) <= drafted | CLINIC:
                    row("named", m[0], f, why=f"On the list: {'; '.join(line_label(r) for r in active if one_name(r['name']) & _holds(m)) or 'no'}.")
    # he had stopped it, and today's plan goes on with it: the words on the line are over, or the plan is an oversight
    for r in active:
        if r.get("use_kind") == "not using" and not one_name(r["name"]) <= drafted and not any(x["med_id"] == str(r["med_id"]) for x in out) and (goes := _goes_on_again(r, plan)):
            row("again", line_label(r), Statement("again", (), goes), med_id=str(r["med_id"]), why=f"On the line since {r['use_on']}: \u201c{r['use_words']}\u201d", by="plan")
    # the same line said twice in the same way is one line; one medicine of one sentence that is said to be taken and not taken is nobody's button
    once: dict[tuple, dict] = {}
    for r in out:
        once.setdefault((r["kind"], r["med_id"] or r["label"].lower(), "" if r["kind"] != "named" else r["said"]), r)
    return list(once.values())


def taken(text: str, active: list[dict], sex: str | None = None) -> list[dict]:
    """Medicines he takes that are not on the list: they count beside the listed ones in this visit's drug check."""
    have, out = [(one_name(r["name"]), _route(r["name"], one_name(r["name"]), r.get("eye") or "")) for r in active], {}
    for f in read(text, sex):
        if f.tail in ("cancel", "whose") or f.kind not in ("takes", "again", "named"):
            continue
        meds = f.meds
        if f.kind == "named" and f.tail not in ("plan", "doubt"):
            t, every = _tokens(f.said)
            now = set() if _NOT_NOW_TAKEN.search(t) and not re.search(r"\bnow\b|\bis on\b|\b(?:takes|uses)\b", t, I) else {every[n][1] for n in _counts(t)}
        elif f.tail == "doubt":      # "He is not on Eliquis. Takes no blood thinners."
            t, every = _tokens(f.said)
            yes, no = {every[n][1] for n in set(range(len(every))) - _counts(t, True)}, {every[n][1] for n in _counts(t, True)}
            meds = [m for m in f.meds if m[1] not in no - yes]
            t = ""
        if f.kind == "named" and f.tail not in ("plan", "doubt"):
            meds = [m for m in f.meds if (m[1] in now or f.tail in ("unknown", "spelled")) and not (_AND_OVER.search(t) and len(f.meds) == 1) and not (_COURSE.search(f"{m[0]} {m[1]}") and re.search(rf"\b(?:last|ago)\b|\bfor {_NUM} days\b", t, I) and not re.search(r"\bbeen (?:using|taking|on)\b", t, I))]
        for name, one, eye, often in meds:
            key = _holds((name, one))
            way = _route(name, key, eye or f.eye, f.said)
            if not key <= CLINIC and not any((key <= h or CLASSES.get(one, frozenset()) & h) and not (way and w and way != w) for h, w in have):
                out.setdefault(key, {"name": _up(name), "eye": eye or f.eye or "NA", "sig": often or f.often or "", "said": f.said})
    return list(out.values())


def stopped_now(text: str) -> frozenset:
    """What he plainly does not take any more by today's words."""
    return frozenset(x for f in read(text) if f.kind == "off" and not f.ran_out and not f.eye for m in f.meds for x in _holds(m))


def ever(text: str) -> list[dict]:
    """Every medicine somebody said he takes or once took: some warnings outlive the medicine (drug_check._floppy_iris). Not a relative's, not a denial."""
    out = {}
    for a, b in sr.sentences(text):
        s = text[a:b]
        if (names := list(MED.finditer(s))) and not _HIS_KIN.search(s) and not re.search(r"\b(?:no|not|never|denies|neither|allerg\w*)\b[^,;]*$", s[:names[0].start()], I) and re.search(r"\b(?:tak\w*|took|us(?:es|ed|ing)|on|stopped|quit|off|prescribed)\b", s, I):
            for m in names:
                out.setdefault(_one_name(m["n"]), {"name": _up(" ".join(m["name"].split())), "said": s.strip()})
    return list(out.values())


def only(text: str) -> bool:
    """Every sentence of it says what he takes, and nothing else stands there."""
    found = [f.said for f in read(text)]
    every = [text[a:b].strip(" .!,;\n") for a, b in sr.sentences(text)]
    return bool(found) and all(any(s in x for s in found) for x in every if x) and sum(map(len, set(found))) >= 0.8 * sum(map(len, every))


def used(m: dict) -> str:
    """The patient's words on a line of the list (migration 062), for every place that shows the line. "" when nobody wrote any."""
    if not m.get("use_kind"):
        return ""
    on = m["use_on"] if hasattr(m["use_on"], "strftime") else dt.date.fromisoformat(str(m["use_on"])[:10])
    return f"{'Does not use it now' if m['use_kind'] == 'not using' else 'Uses it differently'}, said {on:%b} {on.day}, {on.year}: \u201c{m['use_words']}\u201d"


NOT_DONE = f"Not done: {TASK}"      # the technician could not: the physicians have the words now (main.task_done)


def unchecked(tasks: list[dict]) -> list[tuple[dt.date, str]]:
    """(day, the patient's words) of what was said and nobody has checked yet: the open task of the technician. The list does not know it, so an answer about his medicines names it."""
    out = []
    for t in tasks:
        if t["title"] not in (TASK, NOT_DONE) or t["status"] != "open":
            continue
        day = t["created_at"] if hasattr(t["created_at"], "strftime") else dt.datetime.fromisoformat(str(t["created_at"]))
        day = day.date()
        for line in (t.get("detail") or "").splitlines():
            if again := re.match(r"Said again on (\d{4}-\d\d-\d\d):", line):
                day = dt.date.fromisoformat(again[1])
            elif line.startswith("\u201c"):
                out.append((day, line[1:].split("\u201d")[0]))
    return list(dict.fromkeys(out))


def _missing(f: Statement, med, active: list[dict]) -> bool:
    """The list agrees only because it says less: no dose, no directions or no eye where he told them."""
    for r in active:
        if _holds(med) != one_name(r["name"]):
            continue
        eye = med[2] or f.eye
        if f.kind == "off":
            if eye and r["eye"] != eye:
                return True
        elif _strengths(med[0]) and not _strengths(f"{r['name']} {r.get('sig') or ''}") or (med[3] or f.often) and not r.get("sig") or eye and r.get("eye") not in EYES and _is_drop(med, f.said):
            return True
    return False


def fits(words: list[str], active: list[dict]) -> bool:
    """Does the list say by now all of what was said? Only for plain statements that name a medicine: "he forgets the drops" is for a person to settle."""
    for w in words:
        found = read(w)
        if not found or any(f.kind not in ("takes", "off", "again") or not f.meds for f in found) or any(r["task"] for r in compare(found, active)) or any(_missing(f, m, active) for f in found for m in f.meds):
            return False
    return bool(words)
