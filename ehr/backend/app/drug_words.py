"""May the drug of this visit be billed without asking? What the note says about it (charges.py asks here).

Billing a free sample, a drug somebody else paid for, or a whole dose that was not given is a false claim, and there is no end to the ways of saying so ("Threw away the rest.",
"The rep left us two."). So the rule is turned round: every sentence that speaks of the drug, or has a word that smells of it (LOOKED_AT), must be made of known harmless words only
(OK, PLAIN). Anything else is quoted to the biller, who answers with one press. To stop a needless question add a WORD that cannot carry such a meaning, never a looser rule.
"""
import re

from . import scribe_review as sr
from .treatments import DRUGS, heard

_I = re.I
_NAMES = "|".join(rx.pattern for rx, _ in DRUGS)
LOOKED_AT = re.compile(
    rf"{_NAMES}|\binject\w*|\bintravit\w*|\bdrugs?\b|\bvials?\b|\bsyringes?\b|\bdos(?:e|es|ing)\b|\d ?(?:ml|cc|mcg|millilit\w+)\b|\bshots?\b|\bneedle (?:came|clog|slip|bent|bend|broke)"
    # words that speak of who paid, or of a dose that was not whole, wherever they stand
    r"|\bsamples?\b|\bcomplimentary\b|\bcompassionate\b|\bcourtesy\b|\bfoundation\b|\bassistance\b|\bexpanded access\b|\btrials?\b|\benrolled\b|\bmasked\b|\bprotocol\b|\bstudy (?:eye|visit|arm|sponsor|site)"
    r"|\b(?:in|for|part of) (?:a|the|this|our) study\b|\bbag+ed\b|\b\w+bagged\b|\bbagging\b|\bspecialty\b|\baccredo\b|\bcaremark\b|\bfrom (?:her|his|their|the|a) (?:\w+ )?pharmacy\b|\b(?:by|from) (?:the )?pharmacy\b"
    r"|\bpharmacy[- ](?:supplied|provided|sent|delivered|paid|billed)|\bmanufacturer\w*|(?<!insurance )\bcompany\b|\breps?\b|\brepresentative|\bgenentech|\bregeneron|\broche\b|\bnovartis|\bapellis|\bastellas"
    r"|\biveric|\ballergan\b|\babbvie|\bbiogen|\bsandoz|\bamgen|\bno (?:cost|charge)|\bwithout (?:cost|charge)|\bfree (?:of (?:cost|charge)|goods|medic\w+|treatment|one)|\bfor free\b|\bdonat\w+|\bcredit(?:ed)?\b|\bloaned|\bborrowed"
    r"|\breplacement\b|\breplaced by\b|\bprogram\b|\b(?:brought|sent|mailed|shipped|delivered|supplied|provided|gave|paid for|covered|bought|donated) (?:it|this|these|them|one|us|her own|his own|their own)\b"
    r"|\b(?:medication|medicine)\b|\bprocedure (?:was|had to|could|not)\b|\bbox\b|\bplunger\b|\breflux\b|\bbiosimilar|\boptum\b|\bcvs\b|\bwalgreens\b|\bwalmart\b|\bkaiser\b|\bexpress scripts\b|\bresearch\b|\bsponsor|\bgrant\b|\bgratis\b"
    r"|\bj-?codes?\b|\b(?:bill|charge)(?:s|d)? (?:the|it|for|only|her|his|administration|medication|drug)\b|\b(?:not|no need to|only|n['\u2019]t) (?:bill|charge)|\bonly (?:charge|bill|the procedure|administration)|\bpaid (?:by|cash|for)\b|\bpharmacy benefit"
    r"|\bbelongs? to\b|\bpicked (?:it |this )?up\b|\bsupplied\b|\b(?:it|this|this one|syringe|vial)(?: was| is|'s)? provided by|\bprovided the (?:drug|medic\w+)|\bshipped\b|\bordered through\b|\blast patient\b|\bnot all of\b|\bpart of it\b|\bsome of (?:it|the)\b|\bcame (?:back )?out\b|\bran down\b|\bjammed\b"
    r"|\bmade it in\b|\bpulled out\b|\bdropped the\b|\bstopped early\b|\bbefore finishing\b|\bended up\b|\bsmall amount\b(?! of (?:\w+ )?(?:fluid|blood|hemorrhage|exudates?))|\bcovered by the\b|\bbilled by\b|\bcharity\b|\bbuy and bill\b|\bcopay card\b|\bthrough the hospital\b|\bhospital (?:drug|supply|stock)\b"
    r"|\bthrew\b|\bthrown\b|\bwast(?:e|ed|age|ing)\b|\bdiscard\w*|\bspill\w*|\bleak\w* out|\brefluxed|\bhalfway|\bhalf (?:of|the|a|was|went|dose|vial)|\bpartial (?:dose|vial|inject\w*)|\b(?:reduced|lower|incomplete|split)(?: \w+)? dose"
    # said in everyday words, without the drug's name beside them: whose it was, who pays, where it came from
    r"|\bmail(?:ed|s| order)\b|\bship(?:s|ment|ping)?\b|\b(?:stock|inventory|fridge|refrigerator|freezer|cooler|ice pack|supply|supplies|kits?|spare|leftovers?|voucher|coupon|rebate)\b|\b(?:lent|lend|loan|owed?|owes|expir(?:e|ed|es|ing)|smpl)\b"
    r"|\b(?:pay|pays|paying|paid)\b|\bcosts?\b|\bfree (?=with|from|for|this|today|and)|\bfor nothing\b|\bon the house\b|\b(?:our|my) treat\b|\bafford\b|\bbilled\b|\bto bill\b|\btry-?out\b|\bstarter\b|\bearly access\b|\bbridge\b"
    r"|\b(?:brought|handed|dropped off|carried|unpacked|ordered it|got it)\b|\bones? (?:\w+ )?(?:they|she|he|we|that|left|sent)\b|\bone (?:from|of) (?:her|his|their|them|mine|ours|another|dr|the (?:reps?|company|hospital|other))\b|\b(?:not|wasn['\u2019]t|isn['\u2019]t) ours\b|\b(?:theirs|hers|mine)\b|\b(?:finally|it) (?:arrived|got here|made it)\b|\bpharmacist\b|\bonline\b|\bcanad\w+|\bmexico\b"
    r"|\bset aside\b|\bput aside\b|\bused up\b|\bremained\b|\bran back\b|\bgot in\b|\bpulled away\b|\bfor the two of\b|\bboth sisters\b|\btest(?:s|ed|ing)? it against\b"
    # that it was not given today after all
    r"|\bnot (?:performed|done|given|carried out)\b|\bnothing was done\b|\bchanged (?:her|his|their|my|our) minds?\b|\brefused\b|\bthink about it\b|\bleft it alone\b|\bheld off\b|\blet['\u2019]?s wait\b|\bpostpon\w+|\bput off\b|\bskip(?:ped|ping)? (?:it|today|this)\b|\b(?:was|were) given on\b"
    r"|\boffice (?:this morning|yesterday|earlier)\b|\bgo through with\b|\bnever finished\b|\bget one\b|\bdemo\b|\bloaner\b|\bcoordinator\b|\bfilled (?:at|by|through|with)\b|\bjumped\b|\blost (?:most|some|half|part|all|a |the |it)|\bhalf in\b|\bother half\b|\bstocks?\b|\badministering\b|\bmedicaid (?:sent|dropped|supplies|supplied)"
    r"|\bdropped (?:it|this|them) off\b|\bours\b|\bourselves\b|\bto buy\b|\bwe buy\b|\b(?:last|this past) (?:week|month) (?:with|at|by)\b|\bwent in\b|\bthe rest (?:was|went|of it|of the (?:drug|dose|vial|syringe))|\babort\w*|\babandon\w*|\bincomplete\b", _I)

# The whole sentence, or nothing: "Daughter brought her for the injection with her Vabysmo." is something else.
_KIN = "(?:daughter|son|wife|husband|sister|brother|mother|father|family|caregiver|transport|driver)"
_BROUGHT = (rf"^(?:(?:her |his |the )?{_KIN} (?:will )?(?:brings?|brought|drove) (?:her|him|the patient)(?: in| back| here)?|(?:patient|pt|she|he)(?: was| is)? brought in by (?:her|his) {_KIN})"
            r"(?: (?:to|for) (?:the|her|his|every|each|today'?s?)(?: next| second| third)? (?:injections?|shots?|visits?|appointments?))?(?: today)?\W*$")
# Whose it was, in words that are harmless one by one: "Injected the Vabysmo she had with her.", "Her insurance ordered the Vabysmo."
_THE_DRUG = rf"(?:{_NAMES}|drug|medic(?:ation|ine)|vial|syringe)\b"
_IT = rf"(?:{_NAMES}|drug|medic\w+|vial|syringe|injections?)"
_WHO = "(?:patient|pt|she|he)(?: herself| himself)?"
_MONTHS = "january|february|march|april|may|june|july|august|september|october|november|december"
_SOON = (r"(?: injections?\b(?! (?:with|at|here|from|through|by|in (?:her|his|a))\b)|(?: today)? (?:every (?:\w+ )?(?:weeks?|months?|visit)|q ?\d+ ?(?:w|weeks?)?|(?:\d+|two|three|four|five|six|eight|ten|twelve) (?:weeks|months) ago|last (?:week|month|visit)"
         rf"|in (?:{_MONTHS}))\W*$)")
# "After the injection she had mild pain." is about the eye
_FELT = (r" (?:(?:no|mild|some|slight|moderate|transient|brief|minor|a|little|few|more|new|less|better|good|great|only|significant) )*(?:pain|sore\w*|redness|irritation|burning|floaters?|discomfort|scratchiness|tearing|blurr\w*|vision|light perception|"
         r"counting fingers|hand motions?|hemorrhage|bleeding|pressure|headache|issues?|problems?|complaints?|complications?|symptoms?|improvement|was (?:\d+|\w+) (?:weeks|months|days) ago|20/\d)")
_FOR_THE_EYE = (r" (?:right|left(?! ?-?over)|both|wet|dry|amd|armd|nvamd|exudative|neovascular|macular?|diabet\w+|dme|csme|cnvm?|retin\w+|edema|brvo|crvo|rvo|vein|branch|central|eyes?|age|proliferative|myopi[ac]|active|persistent|recurrent|"
                r"residual|subretinal|intraretinal|swelling|fluid|condition|disease|loading|(?:first|second|third|fourth|fifth|sixth|next|last) (?:visit|injection|dose|appointment)(?=\W*$)|other eye|few|month|year|\d|(?:two|three|four|six|eight) (?:weeks|months|injections))\b")
_WHOSE = (rf"{_IT} (?:that |which )?(?:she|he|they|(?:her|his) \w+|(?:the )?patient) (?:has|had|have|got|gets|keeps|kept|orders?|ordered|obtain\w*|owns?)\b(?!{_FELT})"
          rf"|{_IT} (?:is |was )?(?:(?:labell?ed|recorded|meant|intended|marked|reserved) )?(?:of|for) (?:her|his|another|a different|dr|the other)\b(?!{_FOR_THE_EYE})"
          rf"|\b(?:insurance|insurer|plan|va|hospital|pharmacy|friend|{_KIN[3:-1]}|(?:her|his) doctor|other doctor) (?:has |had |will |\w+ and )*(?:has|had|keeps?|kept|orders?|ordered|gives?|gave|gets?|got|obtain\w*|purchase\w*|buys?|bought|sends?|sent) (?:(?:her|him|the|it|this|us|his|their) )*{_IT}"
          rf"|\b{_WHO} (?:has |had )?(?:has|had|gets?|got) (?:(?:her|his) (?:own )?(?:{_THE_DRUG}(?!{_SOON})|injections? (?:with|at home|here|from|through|by|in (?:her|his|a))\b)|the {_THE_DRUG}\W*$|(?:the |this )?{_IT} (?:herself|himself|here|at home|with (?:her|him)|today with (?:her|him)))"
          rf"|\b{_WHO} (?:has |had )?(?:orders?|ordered|obtain\w*|purchase\w*) (?:(?:her|his) (?:own )?{_IT}|(?:the |this )?{_IT} (?:herself|himself|here|at home|with (?:her|him)))|\b{_WHO} (?:has )?(?:obtained|purchased) "
          rf"|{_IT} (?:was |were |is |are )?(?:purchased|ordered|obtained) by (?:the |her |his )?(?!us\b|me\b|our\b|clinic\b|office\b)\w+|{_IT} (?:\w+ )?by (?:her|his) {_KIN}\b"
          rf"|{_IT} (?:was |is )(?:the )?(?:patient's|hers)\b|\bpatient's (?:own )?{_THE_DRUG}(?! (?:injections?|list))|\bthe (?:last|rest) of (?:her|his) {_THE_DRUG}"
          rf"|\b{_WHO} (?:has|had|keeps?|kept) it (?:with|at|here|in (?:her|his))\b|\bdr \w+ (?:injected|gave|did) [^.]*\blast (?:week|month)\b|\b(?:return|back|rtc|visit)\b[^.]*\bwith (?:the|her|his) {_THE_DRUG}\W*$|\b(?:herself|himself|themselves)\b(?! (?:agree[sd]|consent\w*|understands?|understood|asked|wants|elect\w*|reports|denies|had no))")
# Asked about whatever else the sentence says: whose drug it was, or where and when it was given. Harmless words can say that.
ALWAYS = re.compile(rf"{_WHOSE}|^(?:and|plus|with|also) (?:the |her |his ){_THE_DRUG}\W*$|\bus(?:ed|ing) (?:the |her |his |their )*(?:own |patient'?s? |other |last )|\bus(?:ed|ing) (?:her|his|their) (?:{_NAMES}|drug|medic\w+|vial|syringe)|(?:drug|medication|medicine|{_NAMES}) (?:was |is |were )?with (?:her|him|them|the patient|patient)\b"
                    rf"|\bhad (?:the |her |his |their )?(?:own )?(?:drug|medication|{_NAMES}) with\b|\b(?:obtained|received|ordered|got|gotten|bought|came|sent) (?:through|by|from|with) |\bat (?:the |a |an |her |his )?(?:hospital|other|outside|different)\b|\bother (?:office|clinic|hospital|doctor)\b"
                    rf"|\b(?:hospital|insurance)(?:'s)? (?:{_NAMES})|(?:{_NAMES}) (?:of another|(?:by|through|via) (?:her |his |the |their )?(?:medical |health )?(?:insurance|hospital))\b"
                    rf"|\b(?:yesterday|days? ago)\b|\b(?:patient|she|he) (?:did|does|could|would) not (?:have|get|receive|tolerate|want)\b"
                    rf"|\bnot (?:performed|given|carried out)\b|\bnothing was done\b|\bchanged (?:her|his|their|my|our) minds?\b|\brefused\b|\bthink about it\b|\bwas to be (?:given|injected|done)\b|\b(?:was|were) given on\b"
                rf"|\b(?:in|at) (?:dr\.? )?\w+(?:'s)? (?:office|clinic) (?:this|last|on|before|earlier)\b|\b(?:last|this past) (?:week|month) (?:with|at|by)\b|\bobtained via\b|\bat another\b|\bgiven to (?:the|her|his) (?!right|left|eye|other)", _I)
# Read in the notes of OTHER visits: who supplies the drug from now on may be said at a check-up (charges._new_here). It only ever adds a question.
_SUPPLY = (r"pharmac(?:y|ies|ist)|samples?|ship(?:s|ped|ping|ment)?|mail(?:s|ed)?|suppl(?:y|ies|ied|ying)|assistance|foundation|manufacturer|donat(?:ed|ion|es|ing)|enrolled|sponsors?|"
           r"buy(?:s|ing)?|bought|pay(?:s|ing)?|paid|deliver(?:s|ed|y|ing)?|white[- ]bag\w*|brown[- ]bag\w*|free|replac(?:e|es|ing|ement)|program|loaner|accredo|caremark|optum|\w+rx|"
           r"provid(?:e|es|ed|ing)|furnish\w*|sen(?:d|ds|ding|t)|handl(?:e|es|ing)|arrang(?:e|es|ed|ing)|takes? over|no (?:charge|cost)|not (?:bill|charge)|"
           r"br(?:ings?|inging|ought)|reps?|representatives?|gifts?|gifted|(?:gave|gives?|giving|left|leaves?) us|compan(?:y|ies)|genentech|regeneron|roche|novartis|apellis|astellas|from home|(?:her|his|their|patient'?s?) own")
SUPPLY_SQL = rf"\y(?:{_SUPPLY}|has|had|have|got|gets?|gives?|gave|keeps?|kept|orders?|ordered|obtain\w*|owns?|purchase\w*|of|for|with|by|hers|patient's|herself|himself|themselves)\y"
_SUPPLIED = re.compile(rf"\b(?:{_SUPPLY})\b|{_WHOSE}", _I)
_DRUG = re.compile(rf"{_NAMES}|\binjections?\b|\bshots?\b|\bdrug\b|\baccredo\b|\bcaremark\b|\boptum\b", _I)          # these ship nothing else
# "Medicine" and "dose" may be her drops; beside these words they are asked about all the same
_LOOSE, _FROM_OUTSIDE = re.compile(r"\b(?:medicines?|medications?|doses?|vials?|syringes?)\b", _I), re.compile(r"\b(?:donat\w+|ship\w*|deliver\w*|foundation|no charge|no cost|free|assistance|manufacturer|sponsor\w*|white[- ]bag\w*)\b", _I)
# The whole sentence again: "Bring her back in six weeks with the Vabysmo." and "Accredo ships it, bring her back in six weeks." are something else
_BACK = (r"^(?:(?:and |so |please |we |will |we'll )*)bring (?:her|him|(?:the )?patient) back in (?:\d+|two|three|four|five|six|eight|ten|twelve)(?:(?: to |-| or )(?:\d+|two|three|four|five|six|eight|ten|twelve))? (?:days|weeks|months)(?: instead of \w+)?"
         rf"(?: for (?:the |her |his |a |another )?(?:next |repeat )?(?:(?:{_NAMES}) ?(?:injections?)?|injections?|shots?|visit|recheck|exam|oct))?\W*$")
# Samples of tears, named as such: "given samples" alone may be the drug, and so may "Vabysmo and artificial tears samples"
_TEAR = r"(?:(?:artificial|lubricating|preservative[- ]free|refresh|systane) )*(?:tears?|refresh|systane|eye ?lid wipes)(?: drops)?"
_TEARS = (rf"(?<!and )(?<!or )(?<!with )(?<!artificial )(?<!lubricating )(?<!free )(?<!plus )\b{_TEAR} samples?(?: (?:were )?given)?\b(?! (?:and|or|with|plus)\b)", rf"(?<!and )(?<!or )\bsamples? of {_TEAR}\b(?! (?:and|or|with|plus)\b)")
# Taken out before the words are looked at. Only what cannot stand for the drug itself: the rest of the sentence is still read
_NOT_THE_DRUG = re.compile(r"\b(?:fluid|pain|symptom|disease|inflammation|infection|preservative|lesion|leakage|blood|hemorrhage|recurrence|glasses|smoke|tobacco)[- ]free\b|\bfree of (?!charge|cost)|\binsurance company\b"
                          r"|\b(?:flu|influenza|covid|shingles|pneumonia|tetanus|rsv|steroid|cortisone|knee|insulin|b12) (?:shot|injection|vaccine)s?\b|" + _BACK + r"|, not a sample\W*$|" + "|".join(_TEARS) + "|" + _BROUGHT, _I)
# Why a claim was ended, when it surely has nothing to do with the drug: made of these words only
_PAPERWORK = frozenset("""a an and appeal appealed appealing at authorization balance by claim claims code coded codes coding corrected correction coverage date day days deadline deductible denial denied diagnosis duplicate ended error filed filing
file for icd in insurance insurer is it late limit modifier network no not of on or out past payer prior referral small terminated the timely to too twice typing typo visit was window worth wrong""".split())
AHEAD = re.compile(r"\b(?:next|from (?:now|then|here|today|this)|going forward|future|starting|beginning|as of|effective|once|as soon as|when|new year|holidays|upcoming|later|soon|until|will|always|all (?:her|his|their|the)|(?:every|each) (?:time|visit|injection|dose|month)"
                   rf"|after (?:this|today|the)|henceforth|hereafter|takes? over|our last|last (?:own|one)|the others?|from \w+ on|(?:in|from|by|since) (?:{_MONTHS}))\b|'ll\b", _I)
_N = r"(?:\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|sixteen|a|the|first|second|third|fourth|fifth|sixth|next|last|past)"
_THING = r"(?:drug|medication|vabysmo|eylea|faricimab|aflibercept|needle|vial|syringe|it)"
# Harmless as a whole, although a word in it would not be: each is taken out before the words are looked at.
OK = [re.compile(p, _I) for p in (
    _BACK, r"\bno (?:\w+ )?(?:waste|wastage|drug wast\w+|drug was wast\w+|drug discarded|drug thrown away)\b", r"\bnothing (?:was )?(?:wasted|discarded|thrown away)\b", r"\bnone wasted\b",
    r"\b(?:the )?(?:entire|whole|full|complete)(?: labell?ed)? (?:contents?|dose|vial|amount)(?: (?:was|were|of the (?:drug|vial|syringe)))?(?: (?:used|given|injected|administered|delivered))?(?=[\s,.;]|$)",
    r"\b(?:the |used )?(?:speculum|needles?|sharps?)(?: and (?:the )?(?:speculum|needles?|empty (?:vial|syringe)|sharps?))?(?: (?:was|were))? (?:discarded|disposed(?: of)?)(?: (?:safely|properly|in(?:to)? (?:the )?sharps(?: container)?))?\b",
    r"\bempty (?:vial|syringe)(?: (?:was|were))? (?:discarded|thrown away)\b", r"\bsingle[- ](?:use|dose) (?:prefilled )?(?:vial|syringe)\b", r"\bprefilled syringe\b", r"\bpfs\b",
    r"\bno (?:\w+ )?(?:complications?|reflux|issues?|problems?|pain|signs?(?: of \w+)?|infection|endophthalmitis|contraindications?|bleeding|hemorrhage|active infection|allerg(?:y|ies)|side effects?|adverse (?:events?|reactions?)|inflammation|iop spike)\b",
    r"\bwithout (?:any )?(?:\w+ )?(?:complications?|issues?|incident|difficulty|problems?|pain|reflux)\b", r"\b(?:minimal|slight|trace|mild) (?:vitreous )?reflux(?: of vitreous)?\b", r"\buncomplicated(?:ly)?\b",
    *_TEARS, r"\b(?:blood|urine) samples?\b", r"\bnot (?:from )?a sample\b", r"\bdiabetes (?:is )?controlled on partial dose insulin\b", r"\bdiscarded (?:the |her |his )?old glasses\b",
    r"\bpredniso(?:lo)?ne at a lower dose(?: now)?\b", r"\b(?:on )?(?:a |her |his )?(?:reduced|lower) (?:predniso(?:lo)?ne|steroid|insulin|metformin) dose\b",
    rf"(?:\b[\d.]+ ?(?:to|-) ?)?\b[\d.]+ ?(?:mm|millimet\w+)\b(?: (?:posterior|back|behind|from|to|off)\b)?(?: (?:to|from)\b)?(?: the)?(?: limbus)?", r"\bfrom (?:the )?limbus\b",
    r"\b(?:\d ?(?:%|percent) )?(?:subconj\w* )?lidocaine(?: \d ?(?:%|percent))?(?:,? [\d.]+ ?(?:ml|cc))?\b", r"\b[\d.]+ ?(?:ml|cc) (?:of )?(?:\d ?(?:%|percent) )?lidocaine\b", r"\b(?:5|10) ?(?:%|percent) (?:betadine|povidone[- ]iodine)\b",
    r"\b(?:3[0-3]|27) ?-?(?:gauge|ga?)\b(?: (?:half|1/2)[- ]inch\b)?(?: needles?)?", r"\blots?(?: numbers?| no\.?| #)?:? ?(?:is |was )?(?:recorded|logged|documented|(?=[a-z0-9-]*\d)[a-z0-9-]{4,})\b",
    rf"\b(?:every|q|each|in|at|after|to|of|for|x|within|over|by|from|now|extend\w*(?: to)?|interval(?: of| to)?)? ?{_N}(?: ?(?:-|to|or) ?{_N})?[- ]?(?:weeks?|wks?|w|months?|mos?|days?|hours?|years?|yrs?|minutes?|times?|visits?|microns?|um)\b(?: (?:ago|apart|from now|later|interval|old))?",
    r"\b(?:injections?|dose|shot|eylea|vabysmo|avastin|lucentis|number|no\.?|#) ?(?:number |no\.? ?|# ?)?\d{1,3}\b(?: of \d{1,2})?(?! ?(?:mg|ml|cc|mcg|units|of|vials?|syringes?|%|\.\d|/))", r"#\d{1,3}\b", r"\b\d{1,3}(?:st|nd|rd|th)\b",
    r"\bat (?:the )?(?:1[0-2]|[1-9]) o'?clock\b", r"\bdrawn up\b", r"\b(?:flu|covid|shingles|steroid|cortisone|knee) shot\b", r"\b(?:one|two|three|four|five|six|[1-6]) (?:monthly )?loading (?:doses|injections)\b",
    r"\b(?:first|second|third|fourth|fifth|sixth) (?:of \w+ )?(?:monthly )?(?:loading )?(?:injections?|doses?|shots?|eylea|vabysmo|avastin|lucentis)\b", r"\bx ?(?:[3-9]|\d\d)\b", r"\b20/\d{2,3}\b", r"\b(?!(?:1/2|1/3|2/3|1/4|3/4)(?![/\d]))\d{1,2}/\d{1,2}(?:/\d{2,4})?\b(?! of)", r"\b20[12]\d\b",
    r"\b[1-4] ?(?:\+|plus)", r"\b(?:did|does|do|has|have) not (?:respond|work|help|worked|responded)\b", r"\b(?:is |was |are )?not (?:working|covered|responding|controlled|enough|dry|better|improving)\b", r"\bdoesn['\u2019]t (?:work|help)\b",
    rf"\b(?:(?:{_NAMES})(?: has| had)?|she|he|patient|pt|has|had|having) failed\b", rf"\bfailed (?=(?:{_NAMES})|therapy|treatment|step|drops)", r"\b(?:twice|once) (?:a day|daily|a week)\b", r"\btype [12]\b",
    rf"\bfrom (?=(?:{_NAMES})\b)", r"\bnot (?:in )?(?:the )?(?:left|right|other|fellow)(?: eye)?\b", r"\b(?:is |was )?not (?:gone|resolved|active|involved|affected)\b", r"\b\d{3,4} spots\b", r"\b(?:she |he |patient )?(?:cancelled|canceled|skipped|missed) (?:her |his |the )?last (?:visit|appointment|time|month|injection)\b",
    r"\bafter (?:skipping|missing) (?:a|her|his|one) (?:month|visit|dose|injection)\b", r"\b(?:iop|pressure) (?:was |is |of )?\d{1,2}\b", r"\bunder (?=(?:topical|subconjunctival|subconj|sterile|local|aseptic) )", r"\b(?:first|last|next) one\b", r"\brust ring\b", r"\bsub-tenon's\b", r"\bsurgery\b", r"\bdr\.? (?!wast|left|half|free|disc|spill|part|sen[dt]|suppl|g[ai]ve|gift|bought|buys|sampl|provid|pa(?:id|ys)|br[io]|mail|donat|got|ha[sd]\b|order|ship|purchas|obtain|deliver|cover|hand|loan|lent|own\b|s\b)[a-z]+\b(?!'s| (?:ha[sd]|have|will|g[aio]ve?|gets?|got|did|does|sen[dt]|br[io]|order|keeps?|kept|own))", r"\bvitreous sample was not needed\b", r"\b(?:entire |remaining )?overfill (?:was )?discarded\b", r"\bfree of (?:fluid|pain|complications?)\b", r"\b(?:went|going|go) ahead with\b", r"\bsome (?:\w+ )?(?:fluid|blood|heme|swelling|leakage|scratchiness|burning|redness|irritation|pain|soreness|discomfort)\b", r"\bunder the (?:fovea|retina|macula|conjunctiva|lid)\b",
    r"\bno (?:trouble|problems at all|new complaints)\b", r"\b(?:hardly|barely) felt it\b", r"\bhold(?=(?:ing)? (?:at|steady at) (?:every )?\d)", rf"\bnumber {_N}\b|\bnumber (?:1[0-9]|thirteen|fourteen|fifteen|seventeen|eighteen|nineteen|twenty)\b", rf"\bafter {_N} (?:shots|injections)\b",
    r"\bpressures? (?:was |were |is |of )?\d{1,2} and \d{1,2}\b", r"\b(?:pressure )?held with a cotton tip\b", r"\bpressure (?:spiked|rose|went up) to \d{1,2}\b", r"\bdown to \d{1,2}\b", r"\binjection only(?= visit\b| right eye\b| left eye\b)", r"\bkeep it dry\b",
    r"\b(?:performed |given |injected |done )?by me\b", r"\bor two\b(?=[.,;]?$)", r"\bstretch the (?:injections|interval) out\b", r"\bin a row\b", r"\ba little\b(?=,|\.| sore| red| pain| scratch)", r"\bmedically necessary\b", r"\bdoing (?:great|well|fine|better)\b", r"\bso far\b", r"\bkeep going\b",
    r"\bfilter needle\b", r"\b(?:loading|maintenance) phase\b", r"\bsees (?:better|worse|well|the same)\b", r"\b(?:st|it|sn|in) quadrant\b", r"\bwould not go away\b", r"\b(?:height|thickness)(?: was)? \d{2,3}(?: microns| um)?\b", r"\bversus\b", r"\bpreservative[- ]free\b", r"\bper (?:the )?(?:protocol of )?treat[- ]and[- ]extend(?: protocol)?\b", r"\bhand motions?\b",
    r"\b(?:fluid|pain|symptom|recurrence)[- ]free\b", _BROUGHT)]

PLAIN = frozenset("""
a about above acetate active activity acuity add added advanced after afternoon afterward afterwards again agent agents agreed agrees air akten all allergies allergy also alternatives am amd amsler an and anesthesia anesthetic
anesthetics anesthetized angiogram angiography another answer answered anterior anti anti-vegf antibiotic antibiotics antiseptic antivegf anxious any aphakic appear appears applied approved april are area areds areds2 around
artery artificial as aseptic asked asks aspirin assessment assistant assisted at atrophy august auth authorization authorized back bandage baseline be because bedtime been before began behind benefit benefits best betadine better
between bevacizumab bid bilateral bilaterally bleb bleeding blepharitis block blood body both branch break breakfast breaks brimonidine brvo bss but by caliper calipers call calls can care cataract cc cell center
central chair chamber change changed check checked checks chronic clean cleaned cleansed clear clearly clinic closed cnv cnvm combined come comfortable complete completed complication complications condition conditions confirmed
conj conjunctiva conjunctival conjunctivitis consent consented consenting consider continue continued continues continuing controlled conversion cornea corneal cortical counseled counseling count counted counting counts crvo csme cup
cupping curtain cyst cystic cystoid cysts daily date daughter day days december decided decrease deep degeneration demonstrated demonstrates denied denies dermatochalasis detachment detachments developed diabetes diabetic
diagnosis did diffuse diffusely dilated disc discussed discussing discussion disease dme doctor done dorzolamide dr drape draped drive driver driving drop drops drug drusen dry dry-amd due during each early edema education elected
elects elevated eliquis emergency end endophthalmitis epithelial epithelium erm erythromycin every exam explained extend extended extending exudate exudates exudative eye eyelid eyelids eyes fa family father february feel feels
few field fields file fine finger fingers first fixed flashes flat floaters fluid fluorescein flushed focal follow follow-up followed following for foreign formed found fovea friday friend fu full function fundus ga gave gel
general geographic get gets getting given gives giving glaucoma glaucomatous go good got grid had hand handout happy has have he he's heme hemorrhage hemorrhages her here herself high him himself his history hole holidays home
hospital hour hours husband hypertension hypertensive hypopyon i i'll ice icg if image images imaging immediate immediately implant implanted implants impression improved improvement improves improving in inactive included
including increase increased indicated infection inferior inferiorly inferonasal inferonasally inferotemporal inferotemporally inflammation information informed inject injected injecting injection injections injects inserted
instructions insulin insurance intermediate interval into intraocular intraretinal intravit intravitreal intravitreally iodine iol iop irf iris iritis irrigated irrigation is it it's its ivi january july june keep label labeled
labelled lamp large laser lash lashes last latanoprost later lattice le leakage leaking left lens lesion lesions lid lidocaine lids light like likely limbus lisinopril list loading log logged long longer look looks loosely loss
lot lots loupe lt macroaneurysm macula macular maintain maintained maintaining maintenance march margin marked marker marking may measured medication membrane metformin microns microscope mild mildly millimeter millimeters minimal
minute minutes mm mmhg moderate moderately monday monitor month monthly months more morning mother motion movement moxifloxacin much myopia myopic myself nasal nasally near need needed needs neovascular neovascularization nerve
nevus new next nightly nonproliferative normal note noted november now npdr ns nuclear number numbered numbing nurse nvamd observation observe obtained occlusion occlusions oct oct-a octa october od of office ofloxacin ointment ok
okay old on ongoing opted optic options or order ordered os other ou our outcome ozempic pain panretinal paracentesis pars patch patent patient pciol pdr per performed perfused perfusing perfusion peribulbar peripheral periphery
permit persistent persists ph phakic pharmacologic photo photos physician pigment pigmentary pinhole placed plan plana planning plavix please plus port possible post post-injection posterior posteriorly postinjection postoperative
povidone pre-op precautions prednisolone preop preoperative prep preparation prepped present pressure previous previously primary prior prn procedure proceed proceeded proceeding proliferative proparacaine prp pseudophakic pt
pulsating pupil pvd qhs qid quadrant questions quiet rd re reading received recent recently recheck recommend recommendation recommended recorded recurred recurrence recurrent recurs red redness reduce refer reorder repeat
repeated repeating reported reporting reports resolved resolves resolving respond responded responding responds response retina retina's retinal retinas retinopathy retrobulbar return returned returns reviewed reviewing right
rinse rinsed risk risks room rop routine rt rtc rvo rxed s safe safely saline same says sc scan scans schedule scheduled scheduling sclera scleral sclerosis sclerotic second see seen segment september series severe she she'll
she's shield should showing shown shows side signed signs since sister site sites six skin slightly slit smooth smoothly so son soon sore speak specialist speculum spots srf stability stable standard start started starting stated
states status stay stays step step-therapy sterile sterilely sterilized steroid steroids still strict stye sub-tenon sub-tenons subcapsular subconj subconjunctival subconjunctivally subfoveal subretinal subtenon subtenons
successful successfully successfulness sudden sugar superior superiorly superonasal superonasally superotemporal superotemporally supine suprachoroidal suprachoroidally swelling switch switched symptoms t&e tae takes taking talked
tap tear tears tech technician technique temporal temporally tenderness tetracaine tetravisc than that the their them themselves then therapy there these they thickening thicker thickness think thinking thinks thinner third this
through thursday tid time timeout times timolol to today today's together tolerate tolerated tolerating tomorrow tono-pen topical topically total trace traction treat treat-and-extend treatandextend treated treating treatment
treatments triamcinolone tuesday tx tylenol type ulcer unchanged uncomplicated uncontrolled understands understood unlikely until use used usual uveitic uveitis va vascular vegf vein verbal verified very vessel vessels via vision
visit visits visual vitamins vitrectomy vitreous vmt walked walking wants warfarin warning was wave waves we we'll wednesday week weekly weeks well were wet wet-amd when wife wiggle will wiped wish wishes wishing with without
worse worsened worsening worsens would written year years yesterday yet you your
using went observed drawn slowly removed position o'clock dosing doses exp valid small swab cotton initiated instilled inspected midvitreous restart restarted restarting stretch
administered ahead bleed burned burning cavity dilate dilation enlarging evening five great helping hold pleasant quick quickly easy easily read reassured scratchiness shorten shortened shortening six slowly svoa tiny tip tired woman man lady gentleman writing fourth fifth tenth gauge filter perception shot shots medications comes nicely uneventful uneventfully numbed underwent pre-injection preinjection
""".split())

_WORD = re.compile(r"[^\W_]+(?:['\u2019-][^\W_]+)*|[^\s\w.,;:()\"“”'’!/&+-]")


_DIGITS = "one two three four five six seven eight".split()
_MG = re.compile(rf"\b({'|'.join(_DIGITS)})\b(?= ?(?:mg|milligrams?)\b)")


def _strings(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from _strings(v)
    elif isinstance(x, list):
        for v in x:
            yield from _strings(v)


def _sentences(texts):
    """"Dr. Lee" is one name, not the end of a sentence."""
    for text in _strings(list(texts)):
        for line in text.replace("\u2019", "'").splitlines():
            line = re.sub(r"\b(dr|mr|mrs|ms)\. ", r"\1 ", line, flags=_I)
            yield from (line[a:b].strip() for a, b in sr.sentences(line))


OTHERWISE = {"dexamethasone", "methotrexate", "vancomycin", "ceftazidime", "ganciclovir", "foscarnet"}                     # also drops and pills


def _another(said, given) -> bool:
    """A drug is named that is not one of those on the chart ("Eylea injected", and Vabysmo was pressed). The molecule alone is the same drug."""
    return bool(given) and any(x not in OTHERWISE and not any(x == g or g.startswith(x + " ") and "(" in g for g in given) for x in heard(said))


def doubts(texts, labels=(), given=()) -> list[str]:
    """The sentences of these texts (strings, or anything that holds strings) that nobody can be sure about; none: they say nothing that speaks against the bill. All of them: a person
    who is shown only "She was nervous about the Vabysmo" says yes, and the free sample of the next sentence is billed.
    `labels`: what the package of each drug given says it holds ("6 mg", "0.05 ml"); any other amount is asked about.
    `given`: the drugs on the chart; a sentence that names another one is asked about."""
    given = [y for g in given for y in heard(g)]
    amounts = [re.compile(rf"(?<![\d.])0?{re.escape(v.lstrip('0'))}0? ?{u}s?\b", _I) for label in labels for v, unit in [label.lower().split()] for u in ({"mg": r"(?:mg|milligram)", "ml": r"(?:ml|cc|millilit(?:er|re))"}[unit],)]
    # a finding repeats the dictation, often without the full stop
    return list({x.lower().strip(" .,;"): x for x in reversed([*_sentences(texts)]) if ALWAYS.search(x) and LOOKED_AT.search(x) or _another(x, given) or LOOKED_AT.search(x) and not _harmless(x, amounts)}.values())[::-1]


def doubt(texts, labels=(), given=()) -> str | None:
    return next(iter(doubts(texts, labels, given)), None)


def supply(texts, about) -> list[str]:
    """The sentences that speak both of this drug (`about`) and of somebody who supplies or pays."""
    out = []
    for said in _sentences(texts):
        left = _NOT_THE_DRUG.sub(" ", said)
        if _SUPPLIED.search(left) and (_DRUG.search(left) or _LOOSE.search(left) and _FROM_OUTSIDE.search(left)) and about(said):
            out.append(said)
    return out


def paperwork(reason) -> bool:
    """These words of a biller are about the claim only ("filed too late"). Anything else may be about the drug or who paid for it."""
    return all(w in _PAPERWORK for w in _WORD.findall(reason.lower()))


def _harmless(said, amounts) -> bool:
    left = _MG.sub(lambda m: str(1 + _DIGITS.index(m[1])), said.lower().replace("\u2019", "'"))      # "six milligrams" is an amount like "6 mg"
    for rx in (*OK, *amounts, *(rx for rx, _ in DRUGS)):
        left = rx.sub(" ", left)
    return all(w.endswith("'s") and w[:-2] in PLAIN or w in PLAIN or all(p in PLAIN for p in w.split("-")) for w in _WORD.findall(left))
