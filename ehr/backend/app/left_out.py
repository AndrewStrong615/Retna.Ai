"""The two nets behind every other omission check: a treatment given today, or a drug with its own dosing, that is in no entry of the note and
in no question.

coverage.py and coverage_more.py look for known wordings, one kind of thing at a time, and a word beside them ("at the slit lamp", "I would
normally ...") or a misheard name ("Eilia given left eye today") switched them off without a trace. These two start from the other side:
- treatments(): words that say something was DONE to an eye here and now. What it was need not be known.
- drugs(): a known drug with a schedule of its own, behind the assessment or under an instruction, whatever stands beside it.

Rules:
- They run last and can only ADD a question about words nothing else asks about. They never answer, reword or take back a question.
- An unknown name is never offered as a prescription or a billing code: its field is "procedures[treatment]", for which the screen has only the
  words themselves (plan text, or an order). See PROCEDURE / codeOf in web/lib/encounter/model.ts.
- What is no treatment (a test, papers, drops for the exam) and what was done elsewhere, before or later is left alone: _NO_TREATMENT, _OTHER_DAY,
  _NOT_YET. Those lists DROP a question, so they hold whole known wordings only."""
from __future__ import annotations

import re
from functools import lru_cache

from . import coverage as cov
from . import coverage_more as more
from . import own_words, redness
from . import scribe_review as sr
from .ambient import lexicon as L

I = re.I
TREATMENT = "procedures[treatment]"

# ------------------------------------------------------------------------------------------- 1. something was done to an eye
# verbs of the hand: "we epilated three lashes" says enough by itself; the others ("given", "done", "performed") need an eye and a day
_HAND = (r"removed|took out|taken out|pulled|debrided|scraped|epilated|drained|irrigated|lasered|sutured|excised|incised|lanced|expressed|probed|cauteri[sz]ed|tapped|inserted|injected|"
         r"burred|lysed|cut|snipped|shaved|plucked|unroofed|biopsied|cultured|flushed|rinsed|stapled|re-?sutured|re-?bubbled|re-?placed|repaired|revised|re-?positioned|aspirated|syringed|re-?formed|patched|glued|trimmed|ablated|curett?ed|dissolved|stretched|cut out|frozen|punctured|dug out|picked out|lifted out|swept|instilled|popped|needled|(?:took|pulled|got|dug) (?:\w+ ){1,5}out|put in")
# of these, the ones that are said of nothing but today's own work: with an eye they need no "today" ("Left lower lid cyst incised and drained.")
_OURS = re.compile(r"\b(?:incised|drained|epilated|lanced|debrided|curett?ed|burred|popped|irrigated|scraped|probed|syringed|cauteri[sz]ed|(?:plugs?|stitch(?:es)?|sutures?|foreign body|lash(?:es)?|rust ring|dextenza)[^,;.]* (?:inserted|removed|taken out|pulled)|(?:inserted|removed) (?:an? |the |two |one |\w+ )?(?:punctal )?(?:plugs?|stitch(?:es)?|sutures?|foreign body|lash(?:es)?))\b", I)
_IN_OFFICE = re.compile(r"\b(?:in|at) (?:the |our )?(?:office|clinic|chair)\b|\bhere\b(?! for)", I)
_DONE = r"performed|done|completed|given|gave|received|went ahead with|administered|placed|applied|delivered|carried out|treated|put (?:a|an|the)\b|(?:cultures?|biops(?:y|ies)|scrapings?|specimens?)[^,;.]* (?:taken|obtained|collected)"
DID = re.compile(rf"\b(?:{_HAND}|{_DONE})(?!\s*-)\b", I)
HAND = re.compile(rf"\b(?:{_HAND})\b", I)
WE_DID = re.compile(rf"(?:^|\b(?:and|then|so|today|just|also)\W+)(?:we|i)(?:'ve| have)?(?: (?:then|also|just|carefully|gently|successfully))? (?:{_HAND})\b", I)
WE_GAVE = re.compile(r"^\W*(?:(?:and|then|so)\W+)?(?:we|i) (?:performed|did|gave|placed|put|applied)\b", I)
TODAY = re.compile(r"\b(?:today|just now|this visit|this (?:morning|afternoon)|at this (?:visit|time)|in (?:the )?(?:office|clinic) (?:today|now)|right now)\b", I)
WENT = re.compile(r"\btolerated(?! (?:the )?(?:exam\w*|drops|dilation|gonio\w*|depression|refraction|medications?|treatment (?:so far|since)))(?: (?:it|this|that|the (?:procedure|treatment)))?(?: very| quite)? (?:well|fine)\b|"
                  r"\b(?:without|with no|no) (?:any |immediate |apparent |obvious )*(?:complications?|difficult(?:y|ies)|incidents?)\b(?! (?:from|of|with) (?!the procedure))|\bwent (?:very )?(?:well|fine|smoothly)\b|\buneventful(?:ly)?\b|"
                  r"\bwithout (?:any )?(?:issues?|problems?)\b", I)
_SLIT = r"(?:at|under|behind|on) (?:the )?(?:slit[- ]?lamps?|microscope)"
TOOL = re.compile(rf"\b(?:{_SLIT}|under topical|(?:after|with|under) (?:topical |local )?(?:proparacaine|tetracaine|lidocaine|an?a?esthe\w+)|with (?:an? |the )?(?:\w+[ -]){{0,3}}?(?:needle|burr?|spud|forceps|jewell?ers?|blade|scissors|cannula|"
                  r"cotton tip|q-?tip|cautery|laser|tweezers|trephine|curette|speculum)|[\d,.]+ ?(?:spots|shots|pulses|burns|millijoules?|mj|milliwatts?|mw|joules?)|(?:needle|burr|spud|forceps) (?:used|under))\b", I)
_READY = re.compile(r"\bafter (?:(?:informed|written|verbal|signed|obtaining|her|his|the) )*(?:consent|time-?\s?out|(?:a )?discuss\w* (?:of |about )?(?:the )?risks(?: and| ,)? benefits(?: and alternatives)?|(?:the )?risks and benefits (?:were )?(?:discussed|reviewed|explained))"
                    r"(?:(?:,| and| then) (?:(?:a |the )?(?:betadine|povidone|iodine|topical|sterile|lid|time|drops|prep\w*|anesthesia|anaesthesia|out|speculum|scrub)\b ?)+)*", I)      # "After consent and betadine prep Vabismo was given": what comes before the treatment does not name it
SLIT = re.compile(rf"\b{_SLIT}\b", I)
# What was done is no treatment: a test or the exam, papers and talk, drops for the exam, things the patient brought. Judged on the words that name it.
_NO_TREATMENT = re.compile(
    r"\b(?:oct\w*|optical coherence|visual fields?|fields?|field test\w*|hvf|refract\w*|manifest|auto-?\w*|gonio\w*|iop|pressures?|tonomet\w*|tonopen|applanation|pachy\w*|photo\w*|b-?\s?scans?|ultrasound\w*|ubm|scans?|"
    r"angiogra\w*|icg|ffa|fa|topograph\w*|pentacam|biometry|iol ?master|a-?scans?|keratomet\w*|schirmer\w*|exam\w*|dilat\w*|undilated|depress\w*|tests?|testing|tested|imaging|images?|pictures?|measure\w*|calculations?|screening|"
    r"specular|endothelial|cell counts?|counts?|erg|vep|evoked|potentials?|hrt|osmolarity|analysis|evaluat\w*|assess\w*|vergences?|krimsky|orthoptic\w*|swabs?|swabbed|reflex distance|mrd|\w*stain\w*|axial|lengths?|\w{3,}(?:scopy|scopic|metry|graphy|graph|grams?|gramme)|plates?|"
    r"amsler|color plates|cover test|work-?up|study|studies|labs?|blood|a1c|vision|visual acuity|acuity|check\w*|reading|readings|history|hpi|visit|work|"
    r"consent\w*|instructions?|instructed|educat\w*|hand-?outs?|samples?|prescriptions?|rx|precautions?|warnings?|warned|counsel\w*|letters?|reassur\w*|information|brochure|leaflet|pamphlet|appointments?|forms?|notes?|referrals?|"
    r"diagnos[ie]s|advice|advised|options?|cards?|copy|copies|orders?|calls?|results?|reports?|updates?|demonstrat\w*|teaching|training|reminders?|refills?|clearance|authoriz\w*|paperwork|signs|return|"
    r"proparacaine|tetracaine|an?a?esthe\w+|numb(?:ed|ing)?|fluorescein|tropicamide|phenylephrine|mydria\w*|lissamine|rose bengal|dyes?|betadine|povidone|speculum|"
    r"glasses|spectacles|fitting|trial|frames?|makeup|make-up|mascara|shields?|patch|dressing|bandage off|vaccin\w*|tetanus|tdap|flu|covid|insulin|b-?12|allergy shots?|"
    r"nothing|pinhole|prisms?|(?:plus|minus|loose|rigid|scleral|hybrid|soft|hard|new|rgp)(?: \w+){0,2} lens(?:es)?|inflammadry|adenoplus|adeno ?detector|hertel|wavefront|prior auth\w*|surgery date|surgical date|evert\w*|filter|iol|opinion|irrigation test|cotton|q-?tips?|time|course|homework|list|chin|occluder|coupons?|bottles?|syringes?|fit|insertion|chart|dominance|fusion|suppression|breakup|reflex|density|power|packs?|compress\w*|exercises?|diet|decision|permission|choices?|name|report|credit|exposure|that|risks?|benefits?|age|priority|sugar)\b", I)
_EXAM_DROPS = re.compile(r"\b(?:the |her |his |some |more |numbing |dilating |eye ?|one |two |a )*drops?\b(?! of)", I)
_PAPERS = re.compile(r"\b(?:samples?|prescriptions?|consent\w*|exam\w*|discuss\w*|instructions?|precautions?|insulin|flu|covid|allergy|orders?|ordered|referrals?|referred|authoriz\w*|paperwork|appointments?|coupons?|problem list|artificial tears?|tears (?:were )?(?:instilled|applied|given)|lidocaine gel)\b", I)
_SHOT = re.compile(rf"\b(?:{redness.EYE_DRUG}|botox|botulinum\w*|kenalog|mannitol|tepezza|intravenous\w*|iv)\b", I)      # given today, they need no eye
_DRUG = re.compile(rf"\b(?:{redness.EYE_DRUG})\b|{L.ANY_MED.pattern}|\bintra-?\s?vitreal\b", I)
_RED_PART = re.compile(r"\b(?:conjunctiv\w*|(?:epi)?scler\w*|pteryg\w*|pinguec\w*)\b", I)
_WIDENS = re.compile(r"\b(?:cyclopentolate|cyclogyl|mydriacyl|tropicamide|phenylephrine|atropine|homatropine|paremyd)\b", I)         # given in the office they are for the exam
_LENS = re.compile(r"(?<!bandage )(?<!torn )(?<!retained )(?<!stuck )(?<!embedded )\bcontact(?:s| lens(?:es)?)?\b(?! (?:lens )?(?:fragment|piece|remnant))", I)
_IDIOM = re.compile(r"\b(?:done|did) (?:very |so |really |quite )?(?:well|great|fine|good|with|for)\b|\bwell done\b|\b(?:cut|cutting) (?:back|down|out the|the \w+ (?:to|back|down|dose|in half))\b|\bcut (?:the |her |his )?(?:"
                    rf"{L.ANY_MED.pattern}"
                    r")\b|\bplaced on\b(?! (?:the |her |his )?(?:right|left|eye|cornea|ulcer|defect|wound))|\bput (?:her|him|them|you|the patient) on\b|\bgiven (?:her|his|their|the|that|this|these|how|no|up)\b(?! (?:right|left|injection|shot))|"
                    r"\bdelivered (?:by|at \d+ weeks)\b|\bexpressed (?:an? |her |his |their |great |good )?(?:understanding|interest|concerns?|desire|wish\w*|frustration|agreement)\b|\btreated (?:for|with|by)\b(?! (?:laser|cautery|cryo\w*|liquid nitrogen|cross-?\s?linking|\w+ (?:spots|shots)))|\b(?:being|been|gets?|getting) (?:\w+ )?(?:given|treated|done|injected)\b", I)
# done, but not here and now, or not done
_PEOPLE = r"(?:dr\.?|doctor|paramedics?|ems|neighbou?r|nurse|school|optometrist|pediatrician|surgeon|resident before|patient|he|she|they|someone|somebody|(?:other|outside|another) \w+|(?:her|his|their) \w+|mother|mom|father|dad|husband|wife|daughter|son|teacher|coach|coworker|(?:emergency )?room|hospital|er|clinic)"
_ELSEWHERE = re.compile(rf"\b(?:by|from) (?:dr|doctor|another|an? (?:outside|other)|her|his|their|the (?:other|outside|emergency|er|primary|patient|paramedics|surgeon))\b|\bat (?:the |an? |her |his )?(?:urgent care|er|ed|emergency\w*|hospital|other|another|outside|home|surgery|surgeon\w*|time of|school|work)\b|"
                        rf"\bin the (?:emergency|er|ed|hospital|field|ambulance)\b|\belsewhere\b|\b(?:her|him|my)self\b|\b{_PEOPLE} (?:\w+ ){{0,2}}?(?:had|has had|removed|took|pulled|put|gave|irrigated|flushed|rinsed|patched|tried|placed|drained|injected|did(?! not))\b", I)
_OTHER_DAY = re.compile(rf"{more.BEFORE.pattern}|\byesterday\b|\blast (?:night|week|month|year|visit|time)\b|\bago\b|\bpreviously\b|\bprevious\b|\bprior\b|\bhistory of\b|\bstatus post\b|\bs/p\b|\bin (?:the past|childhood|high school)\b|\balready\b|\bused to\b", I)
_NOT_DONE = re.compile(r"\b(?:not|never|next (?:visit|week|month|time)|if|tomorrow|later|scheduled?|approv\w*|\w+n['’]t)\b", I)
_NOW = re.compile(rf"\b(?:{_HAND}|{_DONE}) (?!(?:last|in|yesterday|on|since|\w+ ago)\b)(?:\w+ ){{0,1}}?today\b|\btoday,? (?:we|i) ", I)      # "The suture placed in June was removed today"
_UNDONE = re.compile(r"\b(?:did not|didn['’]?t|not) (?:do (?:it|that)|end up)\b|\b(?:was|had been) the plan\b|\bthe plan was\b|\bplan last visit\b", I)
_NOT_YET = re.compile(r"\b(?:will|to be|can|could|should|needs?|wants?|going to|would|may (?:be|need|have|get|require|want)|might|if|unless|until|ready|consider\w*|plan(?:ning|ned)? to|plan(?:ned)? for|scheduled? (?:for|to)|recommend\w*|suggest\w*|offer\w*|discuss\w*|tomorrow|later|next (?:visit|week|month|time)|"
                      r"declin\w*|refus\w*|defer\w*|postpon\w*|cancel\w*|unable|attempted|usually|typically|often|sometimes|explain\w*|risks?|(?:wo|do|did|does|is|was|were|ca|could|would)n['’]?t|not|never|nothing|no|without|none|instead of|rather than)\b", I)
_NOT_AFTER = re.compile(r"^\W*(?:[\w']+\W+){0,4}?(?:tomorrow|next (?:week|month|visit|time)|in (?:\w+ )?(?:days?|weeks?|months?)|yesterday|last \w+|\w+ (?:days?|weeks?|months?|years?) ago|declined|refused|cancell?ed|deferred)\b", I)
# the words of a sentence that name nothing: what is left is what was treated, or with what
_SMALL = set("""a an the and or of in on at to for with by from into under over without no any was were is are has have had been be being it this that these those her his their our we i you she he they patient patient's
    od os ou right left both eye eyes each side upper lower today now just visit time as scheduled planned usual then also so well very fine tolerated complication complications difficulty issues issue problems problem procedure procedures treatment
    slit lamp lamps microscope needle burr bur spud forceps blade scissors topical proparacaine gauge successfully carefully gently easily uneventful uneventfully smoothly went here clinic office morning afternoon
    one two three four five six seven eight nine ten twelve twenty thirty around about after before first second third fourth dose number out off away all some several performed done completed given gave administered placed applied delivered carried treated put
    removed took taken pulled inserted instilled assessment plan impression exam""".split())
_CUT = re.compile(r"[,;:]\s+|\s+(?:and|then|but|so|because|while|which)\s+(?=(?:we|i|then|it|the|she|he|a|an|also|did|gave)\b)|\s+(?:but|because|therefore)\s+", I)
_RIGHT, _LEFT = {"RT", "E3", "E4"}, {"LT", "E1", "E2"}
_FAMILY = [re.compile(p, I) for p in (r"foreign body|fb\b|rust ring|metal\w*|splinter|glass\b", r"epilat\w*|lash(?:es)?|trichia\w*", r"laser|slt|prp|yag|lpi|photocoagulation|iridotomy|trabeculoplasty|capsulotomy|retinopexy|barrier|spots",
                                      rf"inj\w*|shot|intra-?\s?vitreal|{redness.EYE_DRUG}", r"plugs?\b|punct\w*", r"sutures?|stitch\w*", r"bandage (?:contact )?lens|\bbcl\b", r"chalazi\w*|stye|hordeol\w*|incision and drainage", r"debrid\w*|scrap\w*|epitheli\w*", r"paracentesis|tapped|ac tap")]


# The kinds of treatment that have a name: one code answers for its own kind only ("Laser iridotomy" says nothing of the retinopexy done beside it).
_KINDS = {k: re.compile(rf"\b(?:{p})", I) for k, p in {
    "foreign body": r"foreign body|fb\b|rust ring|metal\w*|splinter|glass\b", "epilation": r"epilat|lash(?:es)? (?:were |was )?(?:removed|pulled|plucked)|(?:pulled|plucked|removed) (?:\w+ ){0,4}lash", "cryo": r"cryo",
    "iridotomy": r"iridotom|iridectom|lpi\b", "retinopexy": r"(?<!pneumatic )retinopex|barrier|prophyla", "capsulotomy": r"capsulotom|discission|yag\b(?! (?:laser )?(?:pi|irid|lpi))", "slt": r"slt\b|alt\b|trabeculoplast",
    "prp": r"prp\b|pan-?\s?retinal|(?:extensive|progressive) (?:or progressive )?retinopathy", "focal": r"focal|(?:macular )?grid (?:laser|pattern|photo)|localized lesion", "suture": r"sutur|stitch",
    "intravitreal": rf"(?:{redness.EYE_DRUG})\b|intra-?\s?vitreal", "subconj": r"sub-?\s?conj", "tenon": r"sub-?\s?tenon", "bulbar": r"(?:retro|peri)-?\s?bulbar", "botox": r"botox|botulin|dysport|xeomin|zeomin|jeuveau", "chalazion": r"chalazi|stye|hordeol",
    "plug": r"(?:punctal )?plugs?\b|closure of (?:the )?(?:lacrimal )?punct", "cautery": r"cauter", "bandage lens": r"bandage (?:contact )?lens|bcl\b", "membrane": r"amnio\w*|prokera|ambio\w*|membrane (?:placed|graft|placement)|membrane on the ocular surface", "crosslink": r"cross-?\s?link|cxl\b", "lid heat": r"lipiflow|blephex|tearcare|ilux\b|intense pulsed", "implant": r"durysta|idose|dextenza|drug[- ](?:delivery|eluting)", "pdt": r"pdt\b|photodynamic|visudyne",
    "gas": r"pneumatic|injection of (?:air|gas)|air or (?:other )?gas|gas bubble", "lid lesion": r"papilloma|skin tag|shav\w+|(?:lid|eyelid|skin) (?:lesion|cyst)|lesion of (?:the )?eyelid|(?:lesion|cyst)[^,;.]* (?:excised|removed|shaved)|excis\w+ of (?:a |the )?(?:lesion|cyst)", "abscess": r"abscess|blepharotomy", "culture": r"scrap|cultur",
    "debridement": r"debrid", "paracentesis": r"paracentesis|chamber tap|tapped|ac tap", "biopsy": r"biops", "irrigation": r"irrigat|flush|rins"}.items()}
_GIVEN = re.compile(r"^\W*(?:the )?[a-z]{5,}(?: (?:number )?\w+)? (?:was |were )?(?:given|administered|injected)\b", I)      # "Vabismo was given in the right eye.": an unknown name is most likely a misheard drug
_COUNT = re.compile(r"\d ?(?:spots|shots|applications|pulses|millijoules?|mj)\b", I)
_ACTS = {"cryo", "botox", "retinopexy", "paracentesis", "debridement", "epilation", "cautery", "membrane", "crosslink", "lid heat", "implant", "pdt", "tenon", "bulbar", "gas"}                  # with "today" these need no verb
# Done in the office on the day it is told: with a verb and an eye these need no "today". Not here: lasers and surgery, which a history names the same way ("SLT done both eyes").
_OFFICE = re.compile(r"\b(?:paracentesis|(?:chamber|vitreous|ac) tap|canthotomy|cantholysis|tarsorrhaphy|laceration|electrolysis|glue|glued|cyanoacrylate|edta|chelation|stromal puncture|needling|scrap\w+|debrid\w+|epilation|epilated|i and d|i&d|"
                     r"incision and (?:curettage|drainage)|shave|skin tag|papilloma|concretions?|milia|cultures?|idose|durysta|lipiflow|irrigation|probing|foreign body|rust ring|bandage (?:contact )?lens|bcl|prokera|amniotic|sub-?\s?tenon\S*|(?:retro|peri)-?\s?bulbar|"
                     r"botox|botulinum|lipiflow|blephex|morgan lens|ac washout|suture lysis|dextenza)\b", I)
_BY_CODE = {"67028": "intravitreal", "67210": "focal", "67228": "prp", "66821": "capsulotomy", "66761": "iridotomy", "65855": "slt", "68200": "subconj", "67500": "bulbar", "67515": "tenon", "67820": "epilation", "68761": "plug", "65430": "culture",
            "65435": "debridement", "65222": "foreign body", "65220": "foreign body", "65205": "foreign body", "65210": "foreign body", "67145": "retinopexy", "67141": "cryo", "67101": "cryo", "65800": "paracentesis", "67105": "retinopexy", "67110": "gas", "67221": "pdt",
            "67700": "abscess", "67840": "lid lesion", "67810": "biopsy", "67800": "chalazion", "67801": "chalazion", "67805": "chalazion", "67938": "foreign body", "92071": "bandage lens", "65778": "membrane", "65779": "membrane", "0402T": "crosslink"}
_LASERS = {"67210", "67228", "67145", "67105", "66821", "66761", "65855", "67221"}
_LASER = re.compile(r"\b(?:laser\w*|slt|alt|prp|yag|lpi|pdt|photocoagulation|iridotomy|trabeculoplasty|capsulotomy|retinopexy|barrier|spots)\b", I)
# what belongs to an injection or a laser and is no treatment beside it: "alphagan was given before and after", "the eye was rinsed with saline"
_STEP = re.compile(r"\b(?:rins\w+|flush\w+|irrigat\w+|alphagan|brimonidine|iopidine|apraclonidine|cotton|q-?tip|antibiotic|speculum|calipers?|pressure|(?:contact|laser|abraham|mainster|goldmann) lens|gel|goniosol|subconj\w* lidocaine|patched)\b", I)
_NEEDLE = {"67028", "67027", "67210", "67228", "67145", "66821", "66761", "65855"}        # what a misheard name in the dictation may be: an injection or a laser


@lru_cache(4096)
def _kinds(words: str) -> frozenset:
    return frozenset(k for k, rx in _KINDS.items() if rx.search(words))


def _sides(words: str) -> set[str]:
    """scribe_review.sides, but "both sutures removed left eye" is one eye."""
    return sr.sides(re.sub(r"\bboth (?!eyes?\b|sides\b|(?:upper|lower) |(?:eye)?lids?\b|(?:right|left)\b)(?=\w)", "", words, flags=I))


_FAR = 400                                                     # letters of a sentence that are read on each side; a dictation without a full stop is one sentence


def _stem(w: str) -> str:
    return re.sub(r"(?:ing|ed|es|s|ion|al)$", "", w)[:7]


@lru_cache(4096)
def _names(words: str) -> frozenset:
    """What was done, with what, or where: the words that are left without the small ones."""
    return frozenset(_stem(w) for w in re.findall(r"[a-z][a-z0-9-]{2,}", words.lower()) if w not in _SMALL)


@lru_cache(1024)
def _pieces(sent: str) -> tuple[tuple[int, int], ...]:
    cuts = [0, *(m.end() for m in _CUT.finditer(sent)), len(sent)]
    return tuple((a, b) for a, b in zip(cuts, cuts[1:]) if re.search(r"\w", sent[a:b]))


@lru_cache(4096)
def _said_done(piece: str, sent: str) -> bool:
    """Do these words say that something was done to an eye at this visit? sent: the words around them."""
    flat = SLIT.sub(" ", _READY.sub(" ", piece))
    went = bool(WENT.search(sent[sent.find(piece):]))
    m = DID.search(flat)
    bare = WENT.sub(" ", TOOL.sub(" ", flat))
    if not m:                                                  # "Eilia left eye today, tolerated well": no verb at all
        rest = sent[sent.find(piece) + len(piece):]
        if not (_kinds(piece) & _ACTS and TODAY.search(piece) and (_sides(sent) or "botox" in _kinds(piece))) and not (_sides(piece) and (_kinds(piece) and _COUNT.search(sent[sent.find(piece):]) or TODAY.search(piece) and re.search(r"^\W*[a-z]+ [\d.]+ ?mg\b", piece, I))) and not (re.search(r"tolerated|complication|difficult", (WENT.search(flat) or WENT.match(rest.lstrip(" ,;")) or [""])[0], I) and _sides(piece) and (TODAY.search(piece) or _kinds(piece) and not re.search(r"\bsurger", piece, I))):
            return False
    before = flat[:m.start()] if m else ""
    before = " ".join(before.split()[-5:])                     # "Because she could not stop rubbing the lashes were epilated today"
    we = list(re.finditer(r"\b(?:we|i)\b", before, I))         # "Since tears do not help we placed plugs": what stands in front of "we" is another clause
    before = re.sub(r"\bwithout \w+", " ", before[we[-1].end():] if we else WENT.sub(" ", before), flags=I)
    if _IDIOM.search(flat) or _ELSEWHERE.search(flat) or _OTHER_DAY.search(flat) and not _NOW.search(flat) or re.match(r"\W*(?:if|unless|until)\b", flat, I) or _NOT_YET.search(before) or m and _NOT_AFTER.search(flat[m.end():]) or _UNDONE.search(sent):
        return False
    # what was done, without why and when ("given today for high pressure", "placed after the exam", "consent obtained and lesion excised")
    named = re.sub(r"\b(?:for|after|before|because of|due to|following|despite)\b(?! (?:the |an? )?(?:injection|consent|(?:\w+ )?test)).*$", " ", _WIDENS.sub(" dilating drops ", bare), flags=I)
    named = re.sub(r"\bconsent (?:was )?(?:obtained|signed|given)[^,;]*?(?:\band\b|,|;)", " ", named, flags=I)
    kinds = _kinds(named)
    known = bool(kinds) or bool(L.ANY_MED.search(named)) or any(rx.search(named) for rx in _FAMILY)
    if not known and (_NO_TREATMENT.search(named) or _EXAM_DROPS.search(named) or _LENS.search(named)):
        return False
    if re.search(r"\bsurger(?:y|ies)\b|\bcataract", named, I) and not TODAY.search(sent) and not _OURS.search(flat):
        return False                                           # "Two cataract surgeries done, both eyes without complications" is told, not done
    if known and _PAPERS.search(named):
        return False
    if m and {x.group().lower() for x in DID.finditer(flat)} == {"injected"} and _RED_PART.search(sent) and not _DRUG.search(sent) and not WE_DID.search(piece):
        return False                                           # "Conjunctiva OD white, today injected." is redness
    if not m:
        return bool(_names(named))
    eye = bool(_sides(sent)) or bool(re.search(r"\bthe eye (?:is|was)\b|\b[rl][ul]l\b", sent, I))
    hand = bool(HAND.search(flat))
    here = bool(TODAY.search(piece)) or not _sides(piece) and len(piece) < 45 and bool(TODAY.search(sent)) and not _OTHER_DAY.search(sent)
    return bool(here and (eye or hand or _SHOT.search(named)) or went and (hand or eye or known) or hand and TOOL.search(piece) or not known and _sides(piece) and _GIVEN.search(piece) or WE_DID.search(piece) or eye and WE_GAVE.search(piece)
                or (eye or re.search(r"\blids?\b|\bpunct", sent, I)) and _OURS.search(flat) or kinds and eye and _COUNT.search(sent)
                or eye and (_OFFICE.search(named) or _IN_OFFICE.search(piece)) or own_words._drugs(named) and _IN_OFFICE.search(piece))


def _eyes_of(c) -> set[str]:
    mods = set(c.modifiers)
    return {"OD", "OS"} if "50" in mods else ({"OD"} if mods & _RIGHT else set()) | ({"OS"} if mods & _LEFT else set())


def _alike(a: str, b: str) -> bool:
    """Do two wordings name the same treatment?"""
    x, y = _kinds(a), _kinds(b)
    if x and y:
        return bool(x & y)
    if any(rx.search(a) and rx.search(b) for rx in _FAMILY):
        return True
    x, y = _names(a), _names(b)
    return bool(x and len(x & y) * 2 >= len(x))


def _is(piece: str, c) -> bool:
    """Does this code stand for what the words name? "Injected" without a name is any injection, "laser" any laser."""
    mine = _kinds(c.description) | ({_BY_CODE[c.code]} if c.code in _BY_CODE else set())
    said = _kinds(piece)
    return bool(said & mine) if said and mine else _alike(piece, c.description)


def _more(piece: str, told: frozenset) -> bool:
    """Does it name a treatment that is not among these?"""
    return bool(_kinds(piece) - told)


def _words(message: str) -> str:
    return " ; ".join(own_words.quoted(message))


def _flat(t: str) -> str:
    return " ".join(re.findall(r"[a-z0-9%]+", (t or "").lower()))


def _quote(piece: str, sent: str, after: str = "") -> str:
    """What the question shows and a press files: the sentence, or of a long one the part up to its next comma ("... with a needle and the rust ring with the burr")."""
    if len(sent.split()) <= own_words.LONG:                    # "Eilia given left eye today. Sorry, right eye.": the correction belongs to it
        return f"{sent} {after}" if re.match(r"(?:sorry|actually|correction|i mean|i meant|make that)\b", after, I) and len(after.split()) <= 10 else sent
    a = sent.find(piece)
    m = re.compile(r"[,;](?=\s)|$").search(sent, a + len(piece))
    return sent[a:m.start()].strip(" ,;")


def _in_plan(piece: str, p: str, eyes: frozenset, kinds: frozenset, unknown: bool, text: str) -> bool:
    """Does this sentence of the plan tell the same treatment in other words?"""
    if _NOT_DONE.search(p) or _PAPERS.search(p) or eyes and _sides(p) and not eyes <= _sides(p):
        return False
    done = bool(DID.search(p) or TODAY.search(p))
    if _alike(piece, p) and not kinds - _kinds(p):
        # Without "done" it could be an order. For what has a code of ours that must be settled (the bill, the treatment history); "Bandage lens right eye" says all there is to say.
        return done or not kinds & set(_BY_CODE.values()) - {"bandage lens", "membrane", "culture", "biopsy"} and not re.search(r"\b(?:return|repeat|remove|remaining|in \w+ (?:days?|weeks?|months?)|order)\b", p, I)
    # the physician wrote the misheard name correctly: "Eylea given left eye today." for "Eilia given left eye today."
    return unknown and done and bool(eyes) and eyes == _sides(p) and bool(_kinds(p)) and not _kinds(p) & _kinds(text)


def treatments(text: str, orders, billing, typed: str, plan: str, asked: str, items) -> list[sr.Item]:
    """The words that say something was done to an eye today, when neither a code, an order, the plan nor another question holds them."""
    if not (DID.search(text) or WENT.search(text) or TODAY.search(text) or _COUNT.search(text)):
        return []
    # a question about the treatment itself; one about the referral or the order in the same sentence files only its own words and answers nothing here
    told = _flat(" ; ".join([*re.findall(r"procedures?\b[^;]*", asked), *(m for _, f, m in items if f.startswith("procedures"))]))
    plans = [plan[a:b] for a, b in sr.sentences(plan or "")]
    spans = [" ".join(text[s:e].split()) for s, e in sr.sentences(text)]
    said = []                                                  # (sentence number, piece, its eyes)
    for i, sent in enumerate(spans):
        after = spans[i + 1] if i + 1 < len(spans) else ""
        if re.match(r"(?:never ?mind|scratch that|strike that|no,? we (?:did not|didn['’]?t|decided)|(?:actually,? )?(?:we|i) (?:did not|didn['’]?t) (?:do|give) (?:it|that))\b", after, I):
            continue
        if (cov.QUESTION.search(sent) or cov.LONG_AGO.search(sent) or cov.HERE_FOR.search(sent) and not TODAY.search(sent) or cov._taken_back(sent, after)
                or i and re.search(r"(?:^|\W)dr\.$", spans[i - 1], I) and re.match(r"\w+ (?:\w+ )?(?:removed|gave|did|placed|injected|drained|put|took)\b", sent, I)):
            continue
        cut = _pieces(sent)
        for own, (a, b) in enumerate(cut):
            k, piece = own, sent[a:b].strip(" ,;")
            near = sent[max(0, a - _FAR):b + _FAR]
            if not _said_done(piece, near):
                continue
            first = max(0, k - 3)
            while k > first and not _names(TOOL.sub(" ", WENT.sub(" ", redness.without(piece)))):       # "SLT left eye, done today without complication": the name stands in front
                k -= 1
                piece = sent[cut[k][0]:b].strip(" ,;")
            named = WENT.sub(" ", TOOL.sub(" ", piece))
            if not _names(named) and not re.search(r"\bprocedure|\btreatment", piece, I) or redness.without(piece) != piece and not HAND.search(redness.without(piece)):
                continue
            if k < own and not _kinds(named) and _NO_TREATMENT.search(named):
                continue                                       # "Specular microscopy, done today both eyes"
            said.append((i, piece, frozenset(_sides(piece) or _sides(near))))
    # Each code answers for the words that name its own kind in its own eye, once. The same treatment told twice is no second one, another kind is.
    left = [(c, _eyes_of(c)) for c in [*billing.procedures, *billing.diagnostics]]
    held: list[tuple[str, frozenset, frozenset]] = []          # what is on the note: the words, their kinds, the eyes
    open_ = []
    for i, piece, eyes in said:
        lines = [x for x in left if _is(piece, x[0]) and (not eyes or not x[1] or eyes & x[1])]
        mine = lines[:1] if not eyes or lines and not lines[0][1] else lines if eyes <= {e for x in lines for e in x[1]} else []      # both eyes may be two lines of the bill
        if mine and any(eyes and eyes <= x[1] for x in mine):
            mine = [next(x for x in mine if eyes <= x[1])]
        if not mine:                                           # a code we do not know, for this eye: it may well be this treatment, and answers for one
            mine = [x for x in left if x[0].code not in _BY_CODE and not _kinds(x[0].description) and re.match(r"[16]\d{4}$", x[0].code) and (not eyes or not x[1] or eyes <= x[1])][:1]
        if mine:
            left = [x for x in left if not any(x is y for y in mine)] + [(c, e - eyes) for c, e in mine if eyes and e - eyes]
            c = mine[0][0]
            held.append((piece + " ; " + c.description, (_kinds(c.description) or (_kinds(piece) if c.code not in _BY_CODE else frozenset())) | ({_BY_CODE[c.code]} if c.code in _BY_CODE else set()), eyes))
            for x in [x for x in left if _is(piece, x[0]) and _kinds(piece) & (_kinds(x[0].description) | {_BY_CODE.get(x[0].code)}) - held[-1][1]]:        # "debrided and bandage lens placed": two codes for one piece
                left.remove(x)
                held[-1] = (held[-1][0], held[-1][1] | _kinds(x[0].description) | ({_BY_CODE[x[0].code]} if x[0].code in _BY_CODE else set()), eyes)
        if not mine or _more(piece, held[-1][1]):
            open_.append((i, piece, eyes))
    needle = [_eyes_of(c) for c in billing.procedures if c.code in _NEEDLE]
    out: list[str] = []
    for i, piece, eyes in open_:
        words, kinds, unknown = _flat(piece), _kinds(piece), not any(rx.search(piece) for rx in (*_FAMILY, *_KINDS.values()))
        if words in told or any(_alike(piece, w) and not kinds - k and (not eyes or not e or eyes <= e) for w, k, e in held):
            continue                                           # asked about, or the same thing told twice
        here = " ; ".join(o.title for o in orders if not eyes or o.eye == "NA" or eyes <= ({"OD", "OS"} if o.eye == "OU" else {o.eye}))
        if words in _flat(here) or any(_alike(piece, o.title) and _said_done(o.title, o.title + ("" if _sides(o.title) else " left eye")) for o in orders if o.title in here):
            continue
        if _STEP.search(piece) and not TODAY.search(piece) and any(not eyes or not e or eyes & e for e in needle):
            continue
        # a misheard name ("Eilia given left eye") may be the injection or laser that is billed for this eye and that no other words name
        may_be = [x for x in left if unknown and x[0].code in _NEEDLE and eyes & x[1] and not (x[0].code in _LASERS and (re.search(r"\b(?:given|gave|injected|received)\b", piece, I) or _LASER.search(text)))]
        if may_be and eyes <= {e for x in may_be for e in x[1]}:
            left = [x for x in left if not any(x is y for y in may_be)]
            continue
        if words in _flat(typed) or any(words in _flat(p) or _in_plan(piece, p, eyes, kinds, unknown, text) for p in plans):
            continue
        quote = _quote(piece, spans[i], spans[i + 1] if i + 1 < len(spans) else "")
        if quote not in out and not any(_alike(piece, q) and not kinds - _kinds(q) and (not eyes or not _sides(q) or eyes <= _sides(q)) for q in out):
            out.append(quote)
    if not out:
        return []
    fb = all(re.search(r"\bforeign body\b", q, I) for q in out) and not any(f == "procedures[foreign body removal]" for _, f, _ in items)
    field, title = ("procedures[foreign body removal]", "Foreign body removal") if fb else (TREATMENT, "Treatment")
    quotes = " and ".join(f'"{q}"' for q in out)
    return [("uncertain", field, f"{title}: something done today was dictated ({quotes}) but is not in the draft")]


# ------------------------------------------------------------------------------------------- 2. a known drug with a schedule of its own
_TURN = re.compile(r"[;:]|\b(?:but|because|so|therefore|instead we|and (?=(?:we|i|i'll|we'll|will|start|begin|add|continue|switch|prescribe|use|then|also)\b)|meanwhile|then)\b|,\s*(?=(?:we|i|i'll|we'll|start|begin|add|continue|switch|prescribe|use|instead|plan)\b)", I)
_GIVE = re.compile(r"\b(?:start\w*|begin\w*|prescrib\w*|add(?:ing)?|continu(?:e|ing)|resum(?:e|ing)|restart\w*|switch\w*|chang(?:e|ing)|try|use|(?:put|get) (?:her|him|them|you|the patient) (?:back )?on|give (?:her|him|them|you|the patient)|want (?:her|him|them|you) on|go (?:with|to|back)|keep|take|increase|decrease|taper|rx|treat\w*(?= with))\b", I)
# in the drug's own part of the sentence these say that it is no instruction of now
_HAS = re.compile(r"\b(?:on|takes?|taking|taken|took|uses|using|used|is|are|was|were|has|have|had|been|currently|already|still|tried|failed|likes?|forgets?|forgot|misses|missed|ran out|stopped|stop|dc|d/c|discontinue|discontinued|ceas\w*|manages?|hold|holding|quit|come off|off|finish\w*|"
                  r"allerg\w*|intoleran\w*|reaction to|response to|side effects?|avoid\w*|no|not|never|without|\w+n['’]t|cannot|instead of|rather than|replac\w*|in place of|declin\w*|refus\w*|normally|usually|would|could|might|may|if|unless|consider\w*|when|"
                  r"option|discuss\w*|talked|went over|think about|down the road|in case|studies|cost of|versus|(?<!we )(?<!i )gave|coupon|maximal|"
                  r"told|asked|wants?|(?:dr|doctor)\.? \w+|her (?:doctor|cardiologist)|brother|sister|mother|father|husband|wife|son|daughter|history of|last (?:visit|time|week|month|year)|ago|since|previously)\b", I)
# in the part before it, only what is said of drugs, or a condition right in front, reaches over the comma ("She takes latanoprost at night, timolol twice a day")
_OF_DRUGS = re.compile(r"\b(?:on|takes?|taking|taken|uses|using|used|tried|failed|has been|had been|currently|already|still|ran out|finish\w*|regimen|current|medications?|meds)\b", I)
_WHEN = re.compile(r"^\W*(?:(?:and|or|but|then|also)\W+)*(?:if|unless|in case|when)\b|\b(?:would|could|might|consider\w*|instead|rather)\b", I)
_UNSURE = re.compile(r"\b(?:if|unless|would|could|might|may|consider\w*|told|asked|when|option|discuss\w*|talked|went over|think about|down the road|in case)\b|\b(?:not|no|never|\w+n['’]t)\W+(?:\w+\W+){0,2}$", I)       # in front of the verb: "if ... add", "not want to add"
_KEEP = re.compile(r"\b(?:do not|don['’]?t|never|not) (?:stop|skip|miss|forget)\b", I)
_FROM = re.compile(r"\b(?:from|swap|replace|instead of|rather than|in place of)\W+(?:(?:the|her|his)\W+)?$", I)
_TAKEN = re.compile(r"\b(?:was |were )?stopped (?:in|by|because|due|last|after|on)\b|^\W*(?:(?:in|the|both|left|right|eyes?|od|os|ou)\W+)*(?:is|are|was|were|has|had|seems?|works?|working|helps?|controls?|tolerat\w+|since|for (?:\w+ )?years|as before from)\b|"
                    r"^[^,;.]*\b(?:(?:was|were|is) (?:too|not|no longer|offered|tapered|the other|given at|an? (?:option|choice))|made no|versus|for (?:the )?(?:dilation|exam)|at (?:urgent care|the er)|from (?:her|his|the|dr)|was stopped|until (?:last|yesterday)|the pressure (?:is|was)|slows?|given today)\b|"
                    r"\b(?:she|he|they|patient) (?:has )?(?:declined|refused|will think|did not want|does not want|wants to wait|prefers not)\b(?=\W*(?:$|it\b|this\b|that\b|about it|for now|today|and will))", I)
_LISTS = re.compile(r"^\W*(?:(?:current|home|ocular|eye|her|his|other) )*(?:medications?|meds|drops|medicines?|allergies)\b", I)
_THEIRS = re.compile(r"\b(?:wrote|writes|written by|(?:note|letter|report|records?) (?:from|by|of)|(?:resident|referral|er|outside|urgent care)(?:'s)? (?:note|letter|report)|plan (?:from |at )?(?:the )?last (?:visit|time)|(?:assessment|impression|plan) (?:from|by|of) (?:the |her |his )?\w+)\b", I)
_OFTEN = own_words.OFTEN
_PUT_IN = re.compile(r"\W*(?:\w+ )?(?:(?:eye )?drops?|ointment|gel) (?:(?:in|into|to|for|on) )?(?:the )?(?:right|left|both|each|od|os|ou)\b", I)      # "Plan: Flubbox drops both eyes."
_HOURLY = re.compile(r"\bevery (?:(?!eight|twelve|8|12)\w+ )?hours?\b|\bhourly\b|\bq[1-6]h\b|\bevery \w+ minutes\b", I)      # nobody takes a drop hourly for years: it is today's instruction, with or without a heading
_SEEN_BY = re.compile(r"\b(?:er|ed|emergency|urgent care|hospital|outside|another|other (?:doctor|eye doctor|clinic)|optometrist|pediatrician|primary care)\b", I)
_GOOD = re.compile(r"\b(?:pressures?|iops?) (?:is |are |looks? |remains? )?(?:very )?(?:good|great|fine|excellent|perfect)\b|\bgood (?:pressures?|control|response|adherence|compliance)\b|\badheren\w+", I)
_HEAD = re.compile(r"(?<!care )(?<!insurance )(?<!health )(?<!drug )\b(?:assessment|impression|plan|a/p)\b|(?:^|[.;]\s+)(?:p|rx)(?=:)", I)


# "Antibiotic drops four times a day right eye": a drug nobody named. "Her drops", "the drops" and "continue" speak of one that is known.
_NAMELESS = re.compile(r"(?:^|[,;:]\s)\W*(?:(?:and|then|also|we will|we'll|i will|i'll|will|please|plan)\W+)*(?:(?:start|begin|use|add|give|try|put|prescribe|rx|treat|instill)\W+)?(?:(?:her|him|them|the patient|patient)\W+(?=on|with|an?\b|some|new|\w+ic ))?(?:(?:on|with|an?|some|new)\W+)*"
                       r"(?P<name>(?:(?:topical|oral|combination|combo|second|third|lubricating|dilating|fortified|antibiotic|steroid|antiviral|antifungal|anti-?inflammatory|nsaid|allergy|antihistamine|pressure|glaucoma|cycloplegic)\s+)*(?:(?:eye )?drops?|ointment|gel|pills?|tablets?)|(?:oral |topical |fortified )*(?:steroids?|antibiotics?|antivirals?|beta[- ]blocker|tears))\b(?P<rest>[^,;.]*(?:,[^;.]*)?)", I)


def nameless(spans: list[str], meds: str, asked: str, items) -> list[tuple[str, str]]:
    if meds.strip() or any(f.startswith("medications") for _, f, _ in items) or any(own_words.drugs_said(x) for x in spans):
        return []                                              # a drug is named somewhere: these are surely its drops
    judged = False
    for i, sent in enumerate(spans):
        head, m = _HEAD.search(sent), _NAMELESS.search(sent)
        if m and (judged or head and head.end() <= m.start("name")) and (_OFTEN.search(m["rest"]) or _GIVE.search(m[0]) and " " in m["name"]) and not re.search(r"\bas (?:before|usual|is|you|she|he)\b|\bunchanged\b", m["rest"], I) and not (cov.QUESTION.search(sent) or cov.LONG_AGO.search(sent) or cov._taken_back(sent, spans[i + 1] if i + 1 < len(spans) else "")) and m["name"].lower() not in asked.lower():
            return [(" ".join(m["name"].lower().split()), sent)]
        judged = judged or bool(head)
    return []


def drugs(text: str, meds: str, asked: str, items, plan: str = "") -> list[sr.Item]:
    """Every known drug with its own dosing that is neither on the medication list of the note nor in a question, when it is told as an instruction:
    behind the assessment or a spoken "plan", or under a verb that gives it."""
    if not (_OFTEN.search(text) or _PUT_IN.search(text)):
        return []
    quoted = {f: _words(m) for _, f, m in items}
    judged, out = False, []
    spans = [" ".join(text[s:e].split()) for s, e in sr.sentences(text)]
    for i, sent in enumerate(spans):
        head = _HEAD.search(sent)
        after = spans[i + 1] if i + 1 < len(spans) else ""
        named = own_words.drugs_said(sent) if _OFTEN.search(sent) or _PUT_IN.search(sent) else ()
        if not named or cov.QUESTION.search(sent) or cov.LONG_AGO.search(sent) or _LISTS.search(sent) or cov._taken_back(sent, after):
            judged = judged or bool(head)
            continue
        for k, (a, b, n) in enumerate(named):
            if any(n == x for x, _ in out):
                continue
            start = max(0, a - _FAR)                           # only the words around it are read, so that a dictation without a full stop stays quick
            own = sent[b:min(named[k + 1][0] if k + 1 < len(named) else len(sent), b + _FAR)]
            dose = _OFTEN.search(own) or _PUT_IN.match(own)
            if dose and re.search(r"[;:]|\b(?:start|stop|add|continue|but|return|follow)\b", own[:dose.start()], I) or not dose:
                # "moxifloxacin and prednisolone four times a day": one schedule for both
                if not (k + 1 < len(named) and re.fullmatch(rf"\W*(?:(?:and|plus|eye|drops?|acetate|ointment|the|also|with|{own_words._STRENGTH})\W*)*", own, I) and _OFTEN.search(sent[named[k + 1][1]:named[k + 1][1] + _FAR])):
                    continue
            if not own_words._known(n) and not own_words.to_use(n, own_words.own_part(f"medications[{n}]", sent)):
                continue                                       # "Suspend Zelotan twice a day"
            if own_words.NO_BOTTLE.search(own) or re.search(r"\b(?:iv|intravenous)\W+$", sent[start:a], I):
                continue
            turns = [start + t.end() for t in _TURN.finditer(sent[start:a])]
            whole = sent[turns[-1] if turns else start:a]
            if len(turns) > 1 and not re.search(r"\w{3}", whole):
                whole = sent[turns[-2]:a]
            # Speech has commas for full stops, so only the drug's own part speaks of it: "no hypopyon", "her son has it too", "vision is stable" in front of it do not.
            *front, lead = whole.split(",")
            if front and not re.search(r"\w{2}", lead) and len(front[-1].split()) <= 4 and not re.match(r"\W*no\b", front[-1], I) and (_GIVE.search(front[-1]) or _HAS.search(front[-1])):
                lead = front.pop() + "," + lead
            carried = any(_OF_DRUGS.search(x) and (own_words.drugs_said(x) or re.search(r"\bdrops?\b|\bregimen\b|\bmed(?:ication)?s\b", x, I)) and not _GIVE.search(x) for x in front) or bool(front and _WHEN.search(front[-1]) and not re.match(r"\W*which\b", front[-1], I))
            gives, lead = _GIVE.search(lead), _KEEP.sub(" ", lead)
            if (carried or _HAS.search(lead) and not (gives and not _HAS.search(_KEEP.sub(" ", lead[gives.end():])) and not _UNSURE.search(lead[:gives.start()]))
                    or not gives and re.search(r"\bwith\W*(?:fortified\W*)?$", lead, I) and not re.search(r"\b(?:alternat\w+|along|treat\w*|dilat\w*|together) with\W*(?:fortified\W*)?$", lead, I) or _FROM.search(lead) or _TAKEN.search(own) or cov.PAST.search(lead) or cov.NOT_MINE.search(lead)
                    or _THEIRS.search(sent[start:a]) or i and re.search(r"\b(?:dr|mr|mrs|ms)\.$", spans[i - 1], I) and _THEIRS.search(spans[i - 1])):
                continue
            course = more.COURSE.search(own) or _HOURLY.search(own)
            if not gives and (not course and any(re.search(r"\bplan\b", x, I) for x in (own, *spans[i + 1:])) or re.match(r"[^,;]*\bnow\b", own, I)):
                continue                                       # told with the assessment, in front of the plan; "cyclopentolate one drop right eye now" is for the exam
            # no verb, nothing new about it: "Assessment: glaucoma both eyes, stable. Latanoprost at bedtime both eyes." is what the patient takes already
            heads = [h.start() for h in _HEAD.finditer(sent[:a])]
            around = " ".join([*([] if heads else spans[max(0, i - 1):i]), sent[heads[-1] if heads else 0:], after])[:3 * _FAR]
            if not gives and (more.TOOK.search(own) or not course and (more.UNCHANGED.search(around) or _GOOD.search(around))):
                continue
            here = judged or bool(head and head.end() <= a) or bool(_HOURLY.search(own) and not any(_SEEN_BY.search(x) for x in (*spans[:i], sent[:a]))) or bool(gives and re.search(r"\b(?:we|i|i'll|we'll|will|let's|please|start|begin|add|prescrib\w*)\b|^\W*(?:use|take|try|keep|put)\b", lead, I))
            if re.search(r"\b(?:later|when|once (?:it|the|she|he|healed)|if|next)\b", re.split(r"[,.;]", own)[0], I) and own_words.names(n, plan):
                continue                                       # "Muro ointment at bedtime later when it is healed" belongs into the plan, and is there
            if not here or own_words.names(n, meds) or own_words.names(n, asked):
                continue
            if any((f.startswith("medications") and any(p in f for p in (n, n.split()[0], *n.split("-"))) or sent in q and f.startswith("medications") and own_words.names(n, f)) for f, q in quoted.items()):
                continue
            out.append((n, sent))
        judged = judged or bool(head)
    out = out or nameless(spans, meds, asked, items)
    return [("uncertain", f"medications[{n}]", f'{n[0].upper() + n[1:]}: a medication was dictated ("{sent}") but is not in the draft') for n, sent in out]


def questions(text: str, orders, billing, typed: str, plan: str, meds: str, asked: str, items) -> list[sr.Item]:
    items = list(items)
    return [*drugs(text, meds, asked, items, plan), *treatments(text, orders, billing, typed, plan, asked, items)]
