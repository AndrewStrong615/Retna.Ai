"""Which words of a phone call put it first on the doctors' lists (app/calls.py).

BEFORE REAL USE AN EYE DOCTOR MUST CONFIRM THIS LIST. It is ours, made from published lists of what an eye clinic must see the same day: the telephone
screening guideline of the American Academy of Ophthalmology (emergent and urgent: sudden loss of vision, pain, new flashes, floaters or a shadow, double
vision, injury, chemicals, trouble after an operation, a red eye with contact lenses, light sensitivity), the emergency triage key of the Canadian
Association of Optometrists, and hospital leaflets on what to watch for after an injection (pain, redness, worse vision).

No list of bad words is ever complete: reviewers wrote 1,000 urgent calls, and about a third say nothing that stands here ("top half of what she sees is not
there"). So whoever is on the phone says with one press whether something is wrong with the eye or the call can wait. These words can only overrule "can wait",
never the other way round. (A list of harmless words that made a call ordinary by itself was built, and a reviewer broke it with 92 of 115 sentences: "one is
still dilated after 3 days", "20/40 last month, 20/400 today". Do not bring it back.)
The reason of a booking is read by the same words, more strictly: that patient is coming, and "cataract evaluation" is nobody's emergency.
A reason without a known word is asked about ("Eye problem" or "Can wait"), unless ordinary() knows every word of it. That list only saves a question: it never closes or lowers anything.
"""
import re
import unicodedata

AFTER_TREATMENT = 30      # days in which an injection, a laser or an operation is named beside a call. Ours: an eye doctor must confirm it, like the words

# What is shown as the reason -> the words. `quiet`: common in the reason of an ordinary booking ("blurry near vision, new glasses"), where the patient is
# coming anyway: there it counts only beside a word of haste (_HASTE). In a call it always counts.
_W = [
    ("pain", False, r"(?:going|about) to explode|eyes? (?:is |are )?on fire|please hurry|holding (?:his|her|the|their) (?:\w+ )?eyes?|crying|pains?|pian|paim|duele\w*|dolor|killing (?:me|him|her)|[7-9]/10|10/10|knife|bruised|aching|achey|painful\w*|hurt\w*|ach(?:e|es|ed|ing|y)|sore(?:ness)?|throb\w*|stabb\w+|agony|excruciating|tender\w*|discomfort|uncomfortable|pressure (?:\w+ ){0,2}(?:behind|in|around|on) (?:\w+ ){0,2}eyes?"),
    ("burning", True, r"burn(?:s|ed|ing|t)?|sting(?:s|ing)?|stung"),
    ("loss of vision", False, r"(?-i:LOV(?= O[DSU]\b)|NLP)|(?:vis(?:ual|ion)?|va) loss(?! (?:cover\w*|insurance))|(?:vis(?:ual|ion)?|va) los(?= o[dsu]\b)|va (?:is )?(?:cf|hm|nlp)\b|loss of (?:site|vison|vission|visoin)|(?:vision|vison|sight) (?:\w+ ){0,6}(?:gone|disappeared|vanished|black|missing)|(?:vision|sight) (?:went|going|gone) down|everything (?:looks |is )?(?:red|hazy)|(?:fue|dejo de) (?:la )?(?:vista|ver)|cant c (?:\w+ ){0,2}(?:out|anything|well|od|os)\b|perd\w+ (?:de )?(?:la |su )?(?:vista|vision)|amaurosis|fugax|(?:went|goes) out like|walk\w* into|(?:can ?no|can|could ?n)['\u2019 ]?t (?:recogni[sz]e|tell (?:\w+ ){0,2}(?:colou?rs?|faces?)|count (?:\w+ )?fingers)|cannot (?:recogni[sz]e|tell (?:\w+ ){0,2}colou?rs?|count (?:\w+ )?fingers)|colou?rs? (?:\w+ ){0,3}(?:washed|faded|dull|gone)|nothing but light|only (?:see\w* )?(?:hands?|light|shapes|shadows)|closing one eye|missing the cup|(?:vission|visoin|vison|sight) (?:lost|comes|came)|comes and goes|no (?:puedo |puede )?(?:veo|ve|ver)\b|(?:20/\d+|went|gone) to nothing|va (?:\w+ )?dropp?\w*|(?:vision|sight|va|v\.a\.) (?:is |has )?down|(?:de|re)creased (?:vision|va|sight)|(?:dec|decr|\u2193) ?(?:vision|va)|(?:lo(?:st|ss)|loss) (?:\w+ ){0,3}va|vl o[dsu]|(?:not|isn|n|aint|no)['\u2019 ]?t? work\w*(?= since| today|$)|(?:eyes?|vision|sight|it) (?:went|goes|keeps going|has gone) (?:out|away|blank)|"
     r"(?:lo(?:st|sing|ses?|ss)|gone|going|no|without|zero) (?:\w+ ){0,4}(?:vision|sight|eyesight)|(?:vision|sight|eyesight) (?:\w+ ){0,3}(?:lo(?:st|ss)|gone|going|out|away|drop\w*|fail\w*)|blind(?:ed|ness)?(?! spots? test)|went (?:black|blk|dark|blank|white|gr[ae]y)|20/[1-9]\d\d|visual fields? (?:\w+ ){0,2}(?:going|gone|low\w*|wors\w*|smaller|down)|"
     r"black(?:ed)?[ -]?out|gr[ae]yed out|(?:every|any)thing (?:is |went |looks )?(?:black|dark|gr[ae]y|white)|dark(?:ness)?|dim(?:mer|med|ming)?|"
     r"(?:can ?no|can|could|does ?n|do ?n|is ?n|not able to|unable to|cannot|can ?t|cant)['’ ]?t? (?:\w+ ){0,2}(?:see|read)(?:ing)?\b(?!(?: (?:you|him|us|anyone|anybody|the doctor|the dr|a doctor|dr|doctor|until)\b(?!['\u2019]?s\b)))|"
     r"(?:not|stopped|barely|hardly|trouble|difficulty|problems?|hard time|hard to|struggl\w+) (?:\w+ ){0,2}(?:seeing|see|reading)\b(?!(?: (?:you|the doctor|dr|doctor)\b))|see(?:s|ing)? nothing|sees? (?:only|less|poorly|badly)"),
    ("vision", True, r"under ?water|dirty (?:windshield|window|glass)|wax paper|looking through|smudge|blur\w*|borros\w*|milky|(?:can ?no|can|wo|will no|could ?n|does ?n)['\u2019 ]?t (?:focus|make out)|cannot (?:focus|make out)|out of focus|smudg\w*|vaseline|(?:washed|faded?) out|fad(?:ed|es|ing)|vision change|fogg?y|fogged|cloud(?:y|ed|ing)|haz[ey]\w*|fuzzy|film|smear\w*|(?:vision|sight|eyesight)(?! (?:forms?|insurance|plan|service|benefits?|coverage|care|test|exam|center|works|screening|therapy|source))|see(?:s|ing)? (?:\w+ ){0,3}(?:worse|different\w*)"),
    ("flashes", False, r"(?<!/)f ?(?:&|/) ?f(?=$|[ ,.;]+(?:x|since|for|new|today|yest\w*|\d|and|o[dsu])\b|[,.;]? *$)|disco lights?|fire ?fl(?:y|ies)|fireworks in|sprinkles|flash(?:es|ing|ed)?|lightning|sparkl\w*|sparks?|strobe\w*|zig ?zags?|shimmer\w*|(?:arcs?|streaks?) of light|lights? (?:streaks?|in (?:my|his|her|the|their))"),
    ("floaters", False, r"(?<!/)f ?(?:&|/) ?f(?=$|[ ,.;]+(?:x|since|for|new|today|yest\w*|\d|and|o[dsu])\b|[,.;]? *$)|snow ?globe|spiders?|(?:black|dark|gr[ae]y) (?:thing|stuff|goo|clouds?)|swimming (?:in|across)|jelly|float\w*|cob ?webs?|(?:black|dark|gr[ae]y|new|moving|blind|red|big|large|little|small|many|lots of|see\w*) (?:\w+ )?(?:spots?|dots?|specks?|strings?|bugs?|hairs?|flies|lines?|blobs?)|spots? in (?:\w+ )?(?:vision|sight|eyes?)|spots? and strings?|strings?(?= in)|gnats?|moscas|manchas|squiggl\w*|tadpoles?|soot|pepper|smok[ey]\w*"),
    ("a curtain or shadow", False, r"(?:coming|came|comes) (?:down|up|across) over|(?:is|are|was) ?n?['\u2019 ]?o?t there|half[ -]?moon|drap(?:e|ed|ing)|(?:smudge|spot|blur|blotch) in (?:the |my |his |her )?(?:cent(?:er|re)|middle)|(?:center|centre|middle|side|bottom|top|part) (?:\w+ ){0,5}(?:gone|missing|not there)|through a straw|blank spots?|bump\w* walls?|curtains?|cortina|block\w* (?:\w+ ){0,2}vision|shad(?:ow|e|es|ed)\w*|veil|shutters?|missing (?:\w+ ){0,3}(?:vision|part|area|half)|bump(?:s|ed|ing) into|hole in (?:\w+ ){0,4}(?:vision|sight|middle|center|looking)|missing (?:the )?(?:middle|center|letters)|(?:gr[ae]y|blank|dark|black|blurry|missing) (?:area|patch|part)|sees? (?:only )?half|half (?:is |are )?(?:gone|missing|black|dark)|(?:letters|words|lines) (?:\w+ ){0,3}(?:missing|not there|moving|jumping)|missed the (?:stairs?|steps?|curb)|half (?:of |the |my |his |her )*(?:\w+ )?(?:vision|sight|field)|side vision|tunnel"),
    ("wavy or distorted", False, r"wavey|(?:print|letters|words|lines) (?:\w+ )?(?:jump\w*|mov\w+|danc\w+)|wav(?:y|es|ing)|distort\w*|crooked|warped|bent|bending|amsler"),
    ("double vision", False, r"doubl(?:e|ed|ing)(?! check\w*| book\w*| dose\w*)|dbl (?:vis\w*|vsn)|diplopia|(?:ve|veo|vision) doble|see(?:s|ing)? (?:two|2)\b(?! (?:doctors|drs))|(?:two|2) of every\w*"),
    ("red or bleeding", False, r"angry looking|looks? angry|(?:eyes?|whites?) (?:\w+ ){0,4}yellow|roj[oa]|red(?:dish|dened|der|ness)?|blood ?shot|bloody|bleed\w*|bled|blood(?! (?:pressure|sugar|test\w*|work|draw|thinners?|glucose|type|lab\w*))|pink ?eyes?|pink|hemorr?h?ag\w*|haemorrhag\w*|hyphema|(?:vit\w* )?hemes?"),
    ("swelling", False, r"golf ball|(?:eye|lid)\w* (?:is |are |looks? )?huge|blisters?|caved in|hinchad[oa]|stye|sty|bumps? on|sw[eo]ll?\w*|puffy|puffed|bulg\w*|popp(?:ed|ing) out|(?:eye|lid)\w* (?:is |are )?(?:shut|closed|stuck|glued)|(?:(?:can ?no|can|wo|will no|does ?n|do ?n)['’ ]?t|does not|not) (?:\w+ ){0,3}open|came open"),
    ("discharge or infection", False, r"gush\w* (?:from|out)|drain\w*|water(?:s|ing) (?:nonstop|non ?stop|constantly|all day|a lot)|discharg\w*|pus\w*|infect\w*|goop\w*|gunk\w*|gooey|oozing|ooz\w*|mattery|mattering|matted|crust\w*|sticky|leak\w*|ulcers?|abscess\w*|shingles|zoster|herpes|endophthalmitis|keratitis|uveitis|iritis|cellulitis"),
    ("light hurts", False, r"light (?:kills|is killing)|sunglasses (?:inside|indoors|in the house)|photophob\w*|(?:light|sun|bright)\w* (?:\w+ ){0,3}(?:sensitiv\w*|bother\w*|hurt\w*)|sensitiv\w* (?:\w+ ){0,2}(?:light|sun)\w*|(?:can ?no|can)['’ ]?t (?:stand|bear|take|tolerate) (?:\w+ )?(?:light|sun)\w*"),
    ("halos", True, r"halos?|haloes|rainbows?|rings? around|glare"),
    ("an injury or something in the eye", False, r"(?:(?:laundry|detergent|tide|dish) (?:pod|soap)s?|peroxide|remover|thinner|cloro|acido|acetone|pesticide|weed ?killer|tear gas|(?:brake|transmission) fluid|antifreeze|twig|screw|fish ?hook|(?:steel|wood|metal)? ?(?:fragment|shard)s?|rock|stone) (?:\w+ ){0,4}(?:in|into|en|to) (?:the |my |his |her |their |an? |both |one |left |right |l |r |rt |lt |baby'?s |toddler'?s )*(?:eyes?|(?:eye)?lids?|od|os|ou)\b|en el ojo|without neutraliz\w*|(?:threw|kicked up) (?:an? )?(?:rock|stone)|fish ?hooks?(?! (?:frame|part|tattoo))|(?:tooth ?pick|staple|dart|bullet|pellet|chlorine|fertilizer|insecticide|plaster|cement\w*|caustic\w*|windex) (?:\w+ ){0,4}(?:in|into|to|en|both) |golpe\w*|explod\w*|paint ?balls?|nail (?:\w+ )?flew|flew (?:in|into|up|at)|grinding|hammer\w*|bear spray|mace|nail glue|curling iron|paws?|finger ?nails?|thorns?|cactus|pencil|eclipse|dry ?wall|(?:used|put) (?:\w+ ){0,3}(?:10|ten|whole bottle)|cl (?:came|fell|stuck|lost)|(?:slept|sleeping) in (?:\w+ )?cls?|(?:get|getting) (?:\w+ ){0,3}(?:contacts?|lens|cl) out|contacts? (?:\w+ )?(?:lens )?(?:stuck|lost)|broke\w* (?:\w+ )?(?:in|into) (?:\w+ )?(?:eyes?|lid)|glass(?:es)? (?:\w+ ){0,3}in (?:\w+ )?(?:eyes?|lid)|piece (?:went|flew|got)|golpe\w*|abras\w*|abraison|lacerat\w*|fractur\w*|(?:orbit\w*|facial) fx|swallow\w*|(?:stitch\w*|sutures?) (?:\w+ ){0,3}(?:out|loose|broke|popped|poking|sticking)|drank|(?:child|kid|baby|toddler|son|daughter|grandson|granddaughter) (?:\w+ ){0,4}(?:into|at) (?:the |her |his |my )?(?:\w+ )?(?:drops|bottle|pills)|contacts? (?:\w+ ){0,4}in (?:for|all|since)|rust(?:y)?|fbs?(?= |$)|f/b|irritat\w*|clawed|gouged|jabbed|branch|(?:chem\w*|alkali|acid) burn|wrong drops?|too (?:much|many) (?:\w+ )?(?:drops?|pills?|meds?|medicines?)|(?:ear drops?|cement|concrete|lime|clorox|windex|detergent|chlorine|pepper spray|grease|hair ?spray|hair dye|nail glue|super glue|hot sauce|jalape\u00f1o|jalapeno) (?:\w+ ){0,4}(?:in|into|on) (?:\w+ ){0,3}(?:eyes?|os|od|ou|face)|tripped|slipped|hit|hits|injur\w*|punch\w*|pok(?:e|ed|ing)|scratch\w*|scrap(?:e|ed)|cut|stab(?:bed|bing|s)?|pierc\w*|trauma\w*|accidents?|crash\w*|fell|fall|fallen|falls|struck|kicked|elbow\w*|black eye|foreign bod\w*|"
     r"(?:something|metal|glass|wood|sand|dirt|dust|splinter|debris|sawdust|sliver|piece|glue|paint|soap|shampoo|bleach|cleaner|perfume|spray\w*|cream|sanitizer|gasoline|oil) (?:\w+ ){0,4}(?:in|into|inside|on|got) (?:\w+ ){0,3}(?:eyes?|there)|"
     r"(?:feels?|felt|feeling) (?:\w+ ){0,3}(?:something|sand\w*|grit\w*|scratchy|rough|glass|foreign)|gritty|stuck (?:in|on|under|behind)|chemicals?|bleach|acid|ammonia|lye|drain cleaner|super ?glue|splash\w*|fireworks?|weld\w*|laser pointer|airbag|assault\w*|dog bite|bit(?:ten)?|contacts? (?:\w+ ){0,3}(?:stuck|lost|torn|ripped|won'?t come out)|overnight (?:\w+ )?contacts?|(?:slept|sleeping) (?:\w+ )?(?:in|with) (?:\w+ )?contacts?"),
    ("the pupil or the lid", False, r"eyes? going (?:in|out|cross\w*)|white (?:dot|thing|patch)|looks? white|tube (?:is )?(?:showing|exposed|out)|(?:cloudy|milky) (?:\w+ )?(?:eyes?|spot)|(?:heavy|drooping) (?:eye)?lids?|flap|nystagmus|(?:white|yellow|red) (?:reflex|glow)|leu[ck]ocoria|eye turned|crossed eyes|pupils?|(?:still|one (?:\w+ ){0,3}) ?dilated|droop\w*|ptosis|(?:eye|lid)\w* (?:\w+ ){0,3}(?:bigger|larger|turn\w*|cross\w*|drift\w*)|white spot"),
    ("headache", True, r"headaches?|migraines?|ha"),
    ("feels ill", False, r"head hurts|wheez\w*|short(?:ness)? of breath|sob|light ?headed|puking|throat|itchy all over|nause\w*|vomit\w*|threw up|throwing up|sick to|dizz\w*|faint\w*|passed out|numb|numbness|tingl\w*|weak(?:ness)?|slur\w*|stroke|confus\w*|jaw|scalp|fever\w*|chills|rash\w*|hives|chest|(?:can ?no|can)['’ ]?t breathe|breath\w*|heart|"
     r"(?:allergic|bad|a) reaction|reaction to|allergic to|pass(?:ing)? out"),
    ("after an operation or injection", True, r"(?:after|since|following|post|had|got|from|ago) (?:\w+ ){0,5}(?:surger\w*|operation|operated|procedure|inject\w*|shots?|laser\w*|cataracts?|transplant|implant|block|stitch\w*|sutures?)|(?:surger\w*|operation|operated|procedure|inject\w*|shots?|laser\w*|stitch\w*) (?:\w+ ){0,5}"
     r"(?:ago|yesterday|today|last|this (?:morning|week)|on (?:mon|tues|wednes|thurs|fri|satur|sun)\w*)|post ?-?op(?:erative)?(?! (?:visit|appointment|appt|check\w*|day|week|month|follow\w*|exam|drops?|instruct\w*))"),
    ("an eye emergency by name", False, r"(?-i:RD|VH|HST(?= O[DSU]\b))|horse ?shoe tears?|ret(?:ina\w*)? (?:is )?det(?:(?:at|a)ch\w*)?\b(?! (?:to|about|form))|ruptured (?:\w+ )?eye ?ball|det(?:at|a)ch\w* retina|rd o[dsu]|(?:retina\w*|vitreous) (?:tears?|detach\w*|breaks?|holes?)|(?:torn|detached) retina|tears? in (?:\w+ )?retina|detachments?|macular holes?|(?-i:PVD)|gca|giant cell|(?:temporal )?arteritis|angle closure|closed angles?|narrow angle attack|"
     r"[bc]r[av]o|(?:vein|artery|venous|arterial) occlusion|papill?edema|disc (?:edema|swelling)|optic neuritis|hypopyon|nvg|neovascular glaucoma|(?:open|ruptured) globe|globe rupture|tumou?rs?|melanoma|new (?:onset |dx )?wet (?:amd|macular)|wet (?:amd|macular) (?:\w+ )?new|new cnv|bp (?:is |of )?(?:1[89]|2)\d\d|"
     r"(?:iop|pressures?|tension) (?:\w+ ){0,4}(?:[3-9]\d)(?!\d|/)|(?<!blood )pressure (?:is |was |too |very |really )*(?:high|up)|high (?:eye )?pressures?|iop (?:high|up)|spikes?"),
    ("something is wrong", False, r"(?:eyes?|vision|sight) (?:\w+ ){0,3}(?:problems?|trouble|funny|weird|strange|odd|wrong|not right|not good)|(?:problems?|trouble|something) (?:\w+ ){0,3}(?:with|in|w) (?:\w+ ){0,2}eyes?|something(?:['\u2019]?s| is)? (?:wrong|not right|off)|(?:not|n['\u2019]?t) (?:feel |look |seem )?right|problem visit|lens (?:\w+ )?(?:moved|out|off|slipped|shifted|dislocated|fell)"),
    ("sudden or getting worse", False, r"(?:started|happened|happening|starting) again|feels like when|getting wrose|flar(?:e|es|ed|ing)|acting up|same day|work[ -]?in|walk[ -]?in|(?:can ?no|can)['\u2019 ]?t wait|cannot wait|(?:needs?|wants?|must|has) (?:\w+ ){0,2}(?:seen|doctor|dr|appointment|appt|come in) (?:\w+ ){0,2}(?:today|now|tonight)|wors\w*|not (?:getting |any |much )*better|no better|not improv\w*|not (?:help|work)\w*|(?:do|does|did|are|is) ?n['’ ]?t (?:help|work)\w*|no change|(?:still|is|are) (?:the )?same|came back|(?:is|it['’]?s) back(?! (?:in|to|from)\b)|getting more|(?:can ?no|can)['’ ]?t (?:take|stand|bear) (?:it|this)|call \w+ (?:back )?now|spread\w*|emergenc\w*|urgen\w*|right away|asap|immediately|hospital|\ber\b|911|scared|worried|panick?\w*|sudden\w*|all of a sudden|severe\w*|terrible|horrible|awful|unbearable|bad"),
]
_HASTE = re.compile(r"\b(?:sudden\w*|today|yesterday|tonight|overnight|last night|this (?:morning|week|weekend|afternoon)|since|woke|just|now|new|started|acute\w*|quick\w*|rapid\w*|hours?|days?|weeks?|wks?|after|s/p|desde|ayer|hoy|de repente|mon(?:day)?|tues?(?:day)?|wed(?:nesday)?|thur?s?(?:day)?|fri(?:day)?|sat(?:urday)?|sun(?:day)?|few|worse\w*|worsen\w*)\b", re.I)
WORRYING = [(name, quiet, re.compile(rf"(?<![\w'’])(?:{rx})(?!\w)", re.I)) for name, quiet, rx in _W]

# One letter wrong, missing, doubled or swapped in a long word is still that word: the desk types while the patient talks. Only words that no ordinary word is that close to.
_LONG = {"painful": "pain", "headache": "headache", "floaters": "floaters", "floater": "floaters", "flashes": "flashes", "flashing": "flashes", "curtain": "a curtain or shadow", "shadow": "a curtain or shadow", "blurry": "vision",
         "blurred": "vision", "swollen": "swelling", "swelling": "swelling", "bleeding": "red or bleeding", "redness": "red or bleeding", "infection": "discharge or infection", "infected": "discharge or infection", "discharge": "discharge or infection",
         "distorted": "wavy or distorted", "suddenly": "sudden or getting worse", "sudden": "sudden or getting worse", "scratched": "an injury or something in the eye", "chemical": "an injury or something in the eye", "diplopia": "double vision", "detachment": "an eye emergency by name", "emergency": "sudden or getting worse", "vision": "vision", "eyesight": "vision", "lightning": "flashes"}
_NOT = {"visions", "discharged", "flushes", "flushing", "flasher", "injection", "injected", "swelled", "fashion", "floated", "certain", "certainly", "visit", "version", "mission", "division", "slashing", "bidding", "breeding", "feeding", "reading", "needing", "medium", "visor", "vising", "redress"}

# "No pain", "denies flashes or floaters", "not in pain", "no more floaters": the words are said to be absent. Only these words, and only where the sentence ends behind them or goes on with an
# errand. No comma list: in "no pain, vision loss" the second half is news. What is left is read like any other call.
_S = (r"(?:eye )?(?:pain|redness|swelling|discharge|irritation)|flash(?:es|ing(?: lights?)?)|floaters?|(?:loss of vision|vision (?:loss|changes?|problems?)|change in vision|blurr?y vision|vision or \w+ changes?)|headaches?|double vision|light sensitivity|injur(?:y|ies)|"
      r"curtain|shadows?|bleeding|fever|problems?|issues?|complaints?|symptoms?|concerns?|changes?")
_ABSENT = re.compile(rf"(?:^|(?<=[.;,]))\s*(?:and |but |the patient |patient |pt |she |he |they )?(?:(?:has |have |having |reports |there is |is |with )?(?:no|denies(?: any)?|denied(?: any)?|not any|not in|not having(?: any)?|without(?: any)?)\s+(?:new |any |more |other )?(?:{_S})"
                     rf"(?:\s*(?:, ?no|, ?or|/|or|nor|and)\s+(?:new |any |other )?(?:{_S}))*(?: at all| today| right now)?|(?:the |her |his |my )?(?:pain|redness|swelling|headache|floaters?) (?:is|are) (?:all )?gone)"
                     r"\s*(?=[.;,]|$|(?:needs?|wants?|just|asks?|asking|calling|requests?|refill|please|pls) )", re.I)

# Everyday expressions that only sound like trouble. Each names its harmless thing in full: "can't see on ...", "dr <any word>" and "in the fall" stood here and swallowed real alarms.
_NT = r"(?:cannot|can(?: ?no)?['\u2019 ]?t)"
_PLAIN = re.compile(r"\b(?:(?:red|pink|yellow|white|blue|green|orange|purple|gr[ae]y|teal|black) (?:bottle )?(?:caps?|tops?(?= (?:drops?|bottles?|refills?|ones?)))|fell (?:behind|asleep)|fall (?:appt|appointment|visit|recall|schedule)|black friday|blackout dates?|double[ -]?(?:check\w*|book\w*)|"
                    r"(?:heart|foot|skin|primary|retina|cornea|glaucoma|diabetes) (?:doctor|dr|medicines?|meds?|pills?)|bad (?:connection|weather|traffic)|weather (?:is )?bad|worried about (?:the )?(?:cost|price|bill|copay)|(?:pharmacy|pharmacist) (?:\w+ )?can ?['\u2019]?t read|"
                    r"(?:(?:does|will) (?:it|(?:the )?(?:surgery|cataract surgery|injection|laser|shot|dilation)) hurt|is (?:the )?(?:surgery|cataract surgery|injection|laser|shot|dilation) painful)(?= ?(?:[?,.;]|$))|emergency contact(?= ?(?:[,.;]|$|info|number|person|name|phone|on file))|how painful (?:is|are)|blood ?(?:work|test)s?(?: results?)?|flu shot|covid (?:shot|vaccine)|"
                    rf"{_NT} (?:find|open) (?:the |my |his |her |their )?(?:bill|portal|invoice|statement|email)s?|{_NT} see (?:the |my |his |her |their )?(?:bill|invoice|statement)s? on ?(?:line|the portal)|(?:bill|invoice|statement|charged?) (?:from|for) (?:\w+ ){{0,3}}(?:surgery|injections?|laser|visit)|vision (?:insurance|plan|coverage|benefits?)|"
                    r"(?:portal|password|website|link|card|login|app|fax) (?:\w+ ){0,2}(?:not|n['\u2019]?t) work\w*|(?:computer|blue light|reading) glasses|"
                    r"(?:order|reorder) contact(?:s| lens(?:es)?)|contact lens(?:es)? (?=rx|orders?|trial|fitting|prescription|supply|exam)|out of (?:town|stock|the office|state)|(?:ran|run|running) out of (?:drops|refills|meds|medicine)|out of (?:drops|refills|meds|medicine)|"
                    rf"post ?-?op (?:visit|appt|appointment|drops|instructions)|blood pressure (?:pills?|medicines?|meds?)|pressure check|half day|(?:large|small) print forms|{_NT} (?:see|make|come|keep) (?:the |her |his |to )?(?:dr|doctor|appt|appointment)(?!['\u2019]?s\b))\b", re.I)

# In the reason of a booking: what the clinic knows already ("corneal ulcer f/u"), unless it is pain or lost vision, and what a pair of glasses is for.
_AGAIN = re.compile(r"[^,;.]*?\b(?:follow[ -]?ups?|f/?u|re-?checks?|recalls?)\b", re.I)
_ROUTINE = re.compile(r"\b(?:(?:(?:trouble|difficulty|hard time|problems?|can ?['\u2019]?t|cannot|hard to) (?:seeing|see|reading|read|driving|drive) (?:far|near|(?:up )?close|distance|(?:the )?board(?: at school)?|at night|small print|signs?|street signs)|(?:trouble|difficulty) (?:reading|driving))(?=[,.;]|$| (?:and )?(?:wants?|needs?|new) )|(?:stitch(?:es)?|sutures?|lesion|tag) removal|"
                      r"[bc]rvo (?=injections?\b|inj\b)|blind spot test|amsler (?:grid )?(?:test|recheck)|pupil(?:lary)? (?:exam|distance|check)|(?:droopy|heavy) (?:eye)?lids?(?=.*consult)(?!.*\b(?:since|sudden\w*|today|yesterday|this|last|new|now|hours?|days?|weeks?|both)\b)|(?:ptosis|blepharoplasty|floaters?(?: laser)?) (?:consult\w*|eval\w*)|dry eyes?,? (?:burning|gritty|sandy(?: feeling)?|stinging|irritat\w*))", re.I)
_ONE_EYE = re.compile(r"\b(?:o\.?[ds]|(?:left|right|one|l|r) eye)\b", re.I)
_AFTER = "after an operation or injection"


_LATELY = re.compile(r"\b(?:had|got|since)\b.*\b(?:today|yesterday|this morning|last (?:night|week)|(?:mon|tues|wednes|thurs|fri|satur|sun)day|(?:days?|weeks?|wks?) ago)\b", re.I)


def _near(word: str, right: str) -> bool:
    """One slip of the finger apart."""
    if abs(len(word) - len(right)) > 1:
        return False
    i = next((n for n, (a, b) in enumerate(zip(word, right)) if a != b), min(len(word), len(right)))
    a, b = word[i:], right[i:]
    return a[1:] == b or a == b[1:] or a[1:] == b[1:] or len(a) > 1 and a[:2] == b[1::-1] and a[2:] == b[2:]


def _tidy(text: str | None) -> str:
    """One space between words, no accents ("visi\u00f3n" is "vision")."""
    return " ".join("".join(c for c in unicodedata.normalize("NFD", text or "") if not unicodedata.combining(c)).split())


def worrying(text: str | None, booked: bool = False, treated: bool = False) -> list[str]:
    """The reasons, in the order of the list above; [] = nothing in the words. booked: the reason of an appointment that is being made; treated: of a patient who had an injection or an operation
    a short time ago, so that any complaint counts."""
    text = _PLAIN.sub(" ", _ABSENT.sub(" ", _tidy(text)))
    if booked:
        text = _ROUTINE.sub(" ", _AGAIN.sub(lambda m: m[0] if {"pain", "loss of vision"} & _found(m[0]).keys() or _WORSE.search(m[0]) else " ", text))
    found = _found(text)
    if booked and all(found.values()) and not (len(found) > 1 and _AFTER in found or found.keys() - {_AFTER} and (treated or _HASTE.search(text) or _ONE_EYE.search(text) and found.keys() & {"vision", "burning"})):
        return []
    if found.keys() == {_AFTER} and (booked or not _LATELY.search(text)):      # "when can she drive after surgery": whoever is on the phone knows
        return []
    return [name for name, *_ in WORRYING if name in found and not (name == "vision" and found.keys() & {"loss of vision", "double vision"})]


_WORSE = re.compile(r"\b(?:sudden\w*|new|now|today|yesterday|since|wors\w*|severe\w*|urgent\w*|emergenc\w*)\b", re.I)


# The reasons nobody has to be asked about: an errand of the clinic, with nothing beside it but whose eye, which known disease and when. One unknown word, and the desk is asked. So a word that a patient
# could use to complain does not belong here ("not", "after", "since", "still", "vision" alone, "see", "drops", "change"): it costs a question that takes no press more than "Book" does.
_BACK = (r"follow(?: |-)?ups?|f/?u|re-?checks?|annual|yearly|routine|recall|return visit|screening|baseline|monitoring|post(?: |-)?op(?:erative)?(?: day)?|pod ?\d|pre(?: |-)?op(?:erative)?|"
         r"\d+(?: ?- ?\d+)?[ -]?(?:weeks?|wks?|months?|mos?|years?|yrs?) (?:po|check|visit|exam)|(?:injection|iop|pressure) (?:visit|only)")      # surely nothing new
_ERRAND = (_BACK + r"|(?:comprehensive|complete|full|dilated|medical|medicare|school|pediatric|kids?|kindergarten|sports|pilot) (?:eye )?(?:exam|check)|(?:eye|vision) exams?|dfe|dilation|new (?:patients?|pts?|glasses|rx|contacts|contact lens(?:es)?)(?: exam| visit)?|np|(?:tech|nurse) visit|"
           r"injections?|inj|eylea|avastin|vabysmo|lucentis|botox|refraction|(?:contacts?|contact lens(?:es)?|cl|scleral lens) (?:fitting|exam|check|training)|(?:glasses|prescription) (?:check|prescription|recheck)|(?:pick ?up|adjust) (?:glasses|contacts)|"
           r"oct(?:/vf)?|vf(?:/oct)?|hvf|rnfl|a[ -]?scan|iol ?master|biometry|pachymetry|topography|gonio(?:scopy)?|erg|icg|fa/icg|fluorescein angiogram|specular microscopy|(?:fundus |nevus )?photos?|yag|slt|lpi|prp|capsulotomy|iop checks?|pressure checks?|"
           r"cataracts?|glaucoma(?: suspect)?|plaquenil|hcq|hydroxychloroquine|amblyopia|strabismus|pterygium|keratoconus|dry (?:eyes?|amd)|macular degeneration|macular pucker|epiretinal membrane|erm|nevus|fuchs(?: dystrophy)?|diabetic(?: eye)? (?:exam|check|retinopathy)|(?:n?p)?dr|dm exam|thyroid eye disease|comp(?:rehensive)?(?: exam)?|cee|npe|mrx|rx checks?|glasses remake|(?:glasses|contacts?) pick ?up|(?:cl|scleral lens) (?:re)?fit|"
           r"chalazion (?:removal|excision|i&d)|(?:lid )?(?:lesion|suture|stitch) (?:removal|biopsy)|bleph(?:aroplasty)?|lasik|prk|icl|cross-?linking|lipiflow|punctal plugs?|low vision|(?:refractive |cataract )?(?:surgery|laser) consult|drop teaching|ocular prosthesis|(?:medication|med) (?:check|review)|"
           r"(?:dmv|driver'?s? license|disability|school|insurance)(?: vision)?(?: form)?|form completion|second opinion|2nd opinion|transfer of care|establish care|re-?scheduled?|(?:discuss|review) (?:cataract surgery|surgery|oct|test results|results)")
_BESIDE = (r"(?:referr(?:al|ed) )?(?:per|with|from|by|for) (?:optometrist|pcp|dr\.? (?-i:[A-Z][a-z]+))|checks?|exams?|examination|eval|evaluation|consult|consultation|eyes?|left|right|both|o[dsu]|patients?|pt|for|and|with|of|the|a|visit|first|second|1st|2nd|next|surgery|laser|session|insertion|measurements?|treatment|dilated|diabetic|diabetes|dm|dry|wet|amd|macular|macula|retinopathy|"
           r"pressure|iop|cornea|corneal|graft|retina|retinal|membrane|optic|nerve|disc|fuchs|lids?|steroid|intravitreal|visual fields?|child|glasses|phaco|suspect|choroidal|b?crvo|brvo|csr|ulcer|abrasion|uveitis|iritis|keratitis|neuritis|pvd|stye|chalazion|ptosis|blepharitis|thyroid|"
           r"cl|contact lens(?:es)?|only|today|in|needs|wants|test results|(?:day|week|wk|month|mo) ?\d+|q ?\d+ ?w|#\d+|(?:24|10|30)-2|(?:\d{1,2}|one|two|three|four|six)(?: ?-? ?\d{1,2})?[ -]?(?:d|days?|wks?|w|weeks?|mos?|m|months?|yrs?|y|years?)|\d")
_KNOWN = re.compile(rf"(?<!\w)(?:{_ERRAND}|{_BESIDE})(?!\w)", re.I)
_BACK, _ERRAND = (re.compile(rf"(?<!\w)(?:{x})(?!\w)", re.I) for x in (_BACK, _ERRAND))
# something that has begun: not an errand unless they come back for it
_FRESH = re.compile(r"\b(?:ulcer|abrasion|uveitis|iritis|keratitis|neuritis|pvd|stye|ptosis|wet(?! amd))\b|\b(?:\d+|one|two|three|four|six)(?: ?- ?\d+)?[ -]?(?:d|days?)\b|\bday ?\d|\b(?:1|one)[ -]?(?:wk|w|week)\b|\btoday\b|\bneeds?\b|\bpressures?\b(?! (?:checks?|visit|only)\b)", re.I)
_WHOLE = re.compile(r"check[ -]?ups?|\d+(?: ?- ?\d+)? ?(?:months?|mos?|years?|yrs?)", re.I)      # nothing beside it
_NEW = re.compile(r"\bnew\b(?! (?:patients?|pts?|glasses|rx|contacts?)\b)", re.I)


def ordinary(reason: str | None, treated: bool = False) -> bool:
    """The reason of a booking is surely an errand ("glaucoma follow-up, 6 months", "Eylea injection OD"), or there is none. "Check right eye" is none. treated: lately, so only what says that they come back for it."""
    text = " ".join((reason or "").split())
    if len(text) < 2 or _WHOLE.fullmatch(text):
        return True
    if re.search(r"[^\W_]", _KNOWN.sub(" ", text)) or _NEW.search(text):
        return False
    return bool(_BACK.search(text) or not treated and _ERRAND.search(text) and not _FRESH.search(text))


def _found(text: str) -> dict[str, bool]:
    found = {name: quiet for name, quiet, rx in WORRYING if rx.search(text)}
    for w in re.findall(r"[a-z]{5,}", text.lower()):
        if w not in _NOT:
            for right, name in _LONG.items():
                if w != right and _near(w, right):      # the word itself was read above, with what stands around it
                    found.setdefault(name, name == "vision")
    return found


# ---------- once they are here ----------

# Which words put a checked-in patient before everybody else (urgent.py), for the technician and the doctor. Far fewer than the words that put a call first: every patient on the list is here today.
# They are those where the guideline above says "at once": vision that went suddenly, a curtain, sudden flashes or double vision, severe pain, pain or lost vision soon after an operation or injection,
# chemicals, a blow or something sharp in the eye, and a few diseases by name. Other worrying words only colour the reason ("red eye", "corneal ulcer"). THE SAME EYE DOCTOR MUST CONFIRM THIS LIST.
_DAY = (r"now|today|yest(?:erday|erdy)?|tonight|over ?night|(?:last|this) (?:night|nite|evening|morning|mornin|afternoon|am|pm)|since am|just (?:happened|started|lost|went)|woke|wakes?|waking|"
        r"(?:an?|one|two|three|few|couple(?: of)?|several|\d+(?: ?- ?\d+)?) ?(?:min(?:ute)?s?|hours?|hrs?)|\d+ ?h|(?:an?|one|two|three|four|couple(?: of)?|few|[1-4]) ?days?|[1-4] ?d|"
        r"(?:since|last) (?:last |this )?(?:mon|tues?|wed(?:nes)?|thu(?:rs?)?|fri|sat(?:ur)?|sun)(?:day)?|since (?:breakfast|lunch|dinner|noon|midnight|\d{1,2} ?(?:am|pm|:\d\d))|started this week|(?:this|over the|since the) weekend|started (?:last |this |on )?(?:mon|tues?|wed(?:nes)?|thu(?:rs?)?|fri|sat(?:ur)?|sun)(?:day)?|x [5-7] ?d(?:ays?)?|this time|ayer|hoy|anoche|esta manana")
_ABRUPT = re.compile(r"\b(?:sud+[ea]*n\w*|(?:gr[ae]y|black)ed out|all at once|abrupt\w*|out of the blue|acute(?:ly)?|out of nowhere|de repente|de pronto|se me fue|repentin\w*|went (?:\w+ )?(?:dark|black|blank|blind|blk))\b", re.I)
_LATE = re.compile(rf"\b(?:{_DAY})\b", re.I)
_SEVERE = re.compile(r"\b(?:ser?ver\w*(?! (?:allerg|dry|itch))|excruciating|agony|unbearable|worst(?! eye)|terrible|horrible|awful|(?:very|really|so|extreme\w*|intense\w*|super|lots? of) (?:bad |much )?(?:eye )?(?:pain\w*|sore|hurt\w*)|pain (?:level )?(?:8|9|10)\b(?!/)|hurts? like (?:crazy|hell)|hurt\w* (?:so|really|very) (?:bad\w*|much)|(?:8|9|10) ?(?:/|out of) ?10|screaming|(?<!after )crying(?! baby)|like hell|fuerte|mucho dolor|killing (?:me|him|her)|"
                     r"(?:can ?no|can|could ?n)['\u2019 ]?t (?:sleep|stand|bear|take|open)|cannot (?:sleep|stand|bear|take|open))\b", re.I)
_VOMITS = re.compile(r"\b(?:vomit\w*|throwing up|threw up|puking|nause\w*|slur\w*|fac(?:e|ial) (?:is )?droop\w*)\b", re.I)
_THIRD = re.compile(r"\b(?:pupils? (?:\w+ ){0,3}(?:bigger|larger|huge|blown|uneven)|(?:big|blown|uneven) pupils?|anisocoria|new (?:onset )?(?:esotropia|exotropia)|eyes? (?:\w+ )?cross\w*|eye turned|lids? (?:is )?droop\w*|droop\w* (?:eye ?)?lids?)\b", re.I)
_NAMED = re.compile(r"(?-i:\b(?:RD|HST(?= O[DSU]\b))\b|\bR\.D\b)|^rd\b|\b(?:rd o[dsu]|ret\w* tears?|(?:white|fixed) pupil|pupil (?:looks |is )?white|papill?edema|(?:retina\w*|rhegmatogenous|horse ?shoe) (?:rd|tears?)|ret(?:ina\w*)? (?:is )?det(?:(?:at|a)ch\w*)?|det(?:at|a)ch(?:ed|ment) retina|blown pupil|pupil blown|fixed (?:\w+ )?pupil|(?:stroke in (?:the |my |his |her )?|eye )(?:eye|stroke)|torn retina|tears? in (?:\w+ )?retina|(?<!vitreous )(?<!vit )detachments?|[cb]rao|artery occlusion|"
                    r"gca|giant cell|arteritis|(?<!congenital )(?<!leber )amaurosis|acute (?:angle|glaucoma|attack)\w*|angle closure(?! suspect| glaucoma)|iop (?:\w+ )?in (?:the )?[4-9]0s|k perf|endophthalmitis|hypopyon|hyphema|(?:open|ruptured) (?:\w+ )?(?:globe|eye ?ball)|globe rupture|orbital cellulitis|corneal (?:perforation|lac\w*)|perforat(?:ed|ing)|"
                    r"iop(?: (?:is|of|was|at|in|the|od|os|ou|right|left|eye))* (?:\d\d ?/ ?)?(?:[4-9]\d)(?!\d| ?min)|pressures?(?: (?:is|of|was|at|in|the|od|os|ou|right|left|eye))* (?:[4-9]\d)(?!\d|/| ?min))\b", re.I)
_CHEMICAL = re.compile(r"\b(?:chem(?:ical)?s?|alkali|(?<!hyaluronic )acid(?! reflux)|acido|chlorine|caustic|fertilizer|insecticide|windex|plaster|cemento|essential oil|gas|ear drops|clear care|pool shock|lysol|mace|stripper|chemc\w*|ammonia|lye|bleach|clorox|cloro|(?:drain|oven) cleaner|cleaner|cement|concrete|lime|(?:super ?)?glue|paint|quimico|(?:pepper|bear|bug|hair) ?spray\w*|tear gas|gasoline|(?:brake|transmission) fluid|antifreeze|acetone|pesticide|weed ?killer|solvent|sanitizer|detergent|(?:laundry|tide|dish\w*) (?:pod|soap)s?|peroxide|(?<!blood )(?<!cornea )thinner|remover|hair dye|(?:hot|boiling) (?:oil|water|grease))\b", re.I)
_BURNT = re.compile(r"\b(?:in|into|en|burn\w*|splash\w*|salpic\w*|spray\w*|squirt\w*|burst|instead|thinking|by mistake|glued|without|quem\w*|directly|(?<=bleach) o[dsu]|both eyes)\b", re.I)
_SHARP = re.compile(r"\b(?:hit|punch\w*|struck|kicked|elbowed|(?:base|soft|basket|foot|racquet|pickle|paint ?|tennis |soccer |golf )balls?(?! (?:coach|player))|(?:ball|puck|bb|cork|cigarette|elbow|fork|rubber band) (?:\w+ ){0,5}(?:to|in|into|hit)|airsoft|airbag|stab(?:bed)?|pierced|penetrat\w*|explo(?:ded|sion)|fireworks?|firecracker|bungee|bb gun|pellet|nail gun|(?:nail|metal|something|piece|glass|wood|rock|stone) flew|hammering|high speed|shrapnel|(?:steel|metal|glass|wood) (?:fragment|shard|splinter)s?|knife|scissors|(?<!brow )pencil|tooth ?pick|staple|dart|bullet|fist|golpe\w*|pegaron|vidrio|exploding|caustic|(?:threw|fly|flew) (?:\w+ )?(?:something )?(?:in|into)|felt something fly|threw something|(?:grinding|drilling) metal|clawed|can ?['\u2019]?t move (?:\w+ )?eye|stick(?! (?:on|with))|"
                    r"fish ?hook(?! tattoo)|dog (?:bite|bit)|cut(?! lashes)|lacerat\w*|curling iron|(?:threw|kicked up) (?:an? )?(?:rock|stone)|(?:glass(?! lens)|metal|nail|thorn|screw|twig|branch|wood|wire|drill|splinter|piece) (?:\w+ ){0,3}(?:in|into|en|to|hit)|popped out)\b", re.I)
_BLOW = re.compile(r"\b(?:trauma\w*|injur\w*|accident|crash|fell(?! (?:off|out|down))|(?:after|a) (?:\w+ )?fall|wire|glass(?! (?:eye|lens))|metal(?! frames?)|poked|branch|thorn|finger ?nail|scratched)\b", re.I)
_MILD = re.compile(r"\b(?:better|fine|mild|minor|slight\w*|a (?:bit|little))\b", re.I)
_TEMPLE = re.compile(r"\b(?:jaw|temporal headache|scalp)\b", re.I)      # giant cell arteritis
_THE_EYE = re.compile(r"\b(?:eyes?(?! (?:exams?|checks?|dr|doctors?|clinic|appt|appointment|visit)\b)|eye ?balls?|eye ?lids?|lids?|face|brow|cornea|pupils?|orbit\w*|o[dsu]|ojos?)\b", re.I)
_CURTAIN = re.compile(r"\b(?:cur?tains?(?! (?:rod|call))|curtin|cortina|(?<!wedding )veil|drapes?|(?<!hurricane )shutters?|shadow (?:\w+ ){0,2}(?:coming|across|over|moving)|half (?:of )?(?:the |my |his |her )?vision|shades? (?:\w+ ){0,2}(?:over|across|com\w*|down|in)|(?:half|top|bottom|part|side) (?:\w+ ){0,4}(?:gone|missing)(?!.*\bglasses))\b", re.I)
_MANY = re.compile(r"\b(?:shower|burst|lots of|millions?|like pepper|hundreds?|thousands?|1000?s|tons|swarm|like crazy)\b", re.I)
_LEAKS = re.compile(r"\b(?:gush\w*|leak\w*|pus|(?:came|come|coming|popped) open)\b", re.I)
_NEW_ONE = re.compile(r"\bnew (?:onset )?(?:flash\w*|double|diplopia|shadows?|curtain)\b|\b(?:flash\w*|double|diplopia)\b.*\b(?:this week|for a week|(?:x )?(?:1|one) (?:week|wk))\b(?! f)", re.I)
_WHOLE_LOSS = re.compile(r"\b(?:lost|gone|disappeared|completely|nothing|missing|going|only see|can ?t c\b|no (?:vision|sight)|not seeing|(?:every ?thing|vision) (?:is )?black|can(?:no|['\u2019 ]?)t see(?! (?:well|clearly|good))|loss of vision|vision loss)\b", re.I)
_EITHER_EYE = re.compile(r"\b(?:o\.?[ds]|(?:left|right|one|l|r|lt|rt) eye)\b", re.I)
_OUT_OF = re.compile(r"\blost (?:\w+ )?(?:vision|sight)|\b(?:can ?no|can)['\u2019 ]?t see (?:\w+ )?(?:out of|from)\b", re.I)
_LONG_KNOWN = re.compile(r"\b(?:cataract\w*|amd|macular|glaucoma|amblyop\w*|lazy|low vision|prosthe\w*|eval\w*|glasses|rx|annual|gradual\w*|slow\w*|chronic\w*|long ?standing|years?|yrs?|months?|mos)\b", re.I)
# What was, or happened to somebody else. Only wordings of the past: who is on the phone ("mom says son got hit in the eye") and how old the patient is ("8 year old") say nothing against it.
_REL = r"(?:mother|father|mom|dad|sister|brother|parents?|grand(?:mother|father|ma|pa)|aunt|uncle)"
_WAS = re.compile(rf"\b(?:h/?o|hx|histor\w+|s/p|status post|prior|previous\w*|(?<!for )(?<!needs )repair(?:ed|s)?|(?<!and )(?<!pupil )(?<!pupils )fixed(?! (?:\w+ )?pupil)|resolved|healed|ruled out|r/o'?d|(?:years?|yrs?|months?|mos?) (?:ago|back)|(?:for|x|over|last|past) (?:\w+ )?(?:years?|yrs?|months?|mos?)|as a (?:child|kid)|20[0-2]\d|19\d\d|"
                  rf"annual\w*|yearly|routine (?:exam|visit|check\w*)|family h\w+|fhx?|{_REL} (?:had(?!.*\b(?:left|right|o[ds])\b)|went blind)|long ?standing|stable|not new|precautions?|works (?:in|at|with|for)|chemical (?:plant|factory|engineer))\b", re.I)
_THEIRS = re.compile(rf"\b{_REL} (?:has|w/|with|lost)\b[^,;.]*|\b(?:husband|wife|friend) lost\b[^,;.]*", re.I)      # "mom has RD, wants to be checked"; "mom has sudden vision loss" is the patient
_CHECK_ME = re.compile(r"\b(?:check(?:ed)?|check-?up|screen\w*|baseline|dilated|annual|routine)\b", re.I)
_ITEM = r"(?:(?:sud+[ea]n|new|acute|severe) )*(?:flash\w*|floaters?|f/f(?:/c)?|curtains?|shadows?|veil|pain(?! relief)|diplopia|double vision|(?:vision|vis) loss|loss of (?:vision|sight)|vomiting|nausea|trauma|injur\w*|detach\w*|(?-i:RD)|chemicals?)"
# a whole list is denied where it ends in "or", or has three of them and the sentence is over; "no pain, vision loss" is none
_DENIED = re.compile(rf"\b(?:no|denies|denied|without|negative for) (?:any )?{_ITEM}(?: ?[/,] ?(?:no )?{_ITEM})*,? ?(?:or|nor|/) ?(?:no )?{_ITEM}\b|\b(?:no|denies|denied) (?:any )?{_ITEM}(?:, ?{_ITEM}){{2,}}(?= ?(?:[.;]|$))|\(-\) ?{_ITEM}|\bno longer (?:sees?|has|any) {_ITEM}", re.I)
_SAID_NO = re.compile(rf"\b(?:no|not|denies|denied|without) (?:any )?{_ITEM}(?: ?(?:/|,? or|,? nor|,? no) ?{_ITEM})*\b|\b(?:(?:mild(?:ly)?|slight(?:ly)?|a (?:little|bit)|minimal) (?:sore\w*|tender\w*|pain\w*|scratchy|discomfort|ach[ey]\w*|irritat\w*)|pain[ -]free|pain (?:management|relief|med\w*|pills?)|did ?n['\u2019 ]?t hurt)\b|"
                      r"\b(?:rd|detach\w*|tears?|gca|crao|perforation) (?:(?!needs?|sent|referred|for|here|asap|urgent\w*|per)\w+ ){0,2}(?:surgery|laser\w*|repair\w*|biopsy|follow\w*|f/?u|glued)\b(?! (?:\w+ )?(?:asap|needed|urgent\w*))|\b(?:gca|giant cell arteritis|temporal arteritis)\b(?=[^.;]*\b(?:steroids?|predni\w*))|\b(?:steroids?|prednisone) for gca\b|\b(?:old|chronic) (?:angle closure|[cb]r[av]o|rd|detachment|ret\w* tear)\b|\b(?:pain|headache|vision loss) (?:is |has )?(?:gone|better|resolved|much better|improv\w+)", re.I)
# known for long, or what a pair of glasses is for: unless it came suddenly
_SETTLED = re.compile(r"\bblind (?=(?:[^,;]* )?(?:since (?:birth|child\w*)|from))|\bblind (?:in )?(?:the |my |his |her )?(?:right|left|o[ds]|r|l)\b(?=.*\b(?:annual|glasses|exam)\b)(?!.*\b(?:since (?!birth|child)|yest\w*|last night|this morning)\b)|\b(?:can ?no|can|could ?n)['\u2019 ]?t see (?:\w+ ){0,2}(?:(?:with(?:out)?|w/o?) them\b|(?:without|w/o) (?:\w+ )?glasses\b|(?:with|w/) (?:\w+ )?(?:glasses|contacts|readers|lenses)\b(?!.*\b(?:since|yest\w*|today|last night|this|x|days?|hours?)\b))|"
                      r"\b(?:(?:can ?no|can|could ?n|does ?n)['\u2019 ]?t|does not) see (?:near|far|up close|the computer|(?:the )?board|letters|to drive|20/20)\b", re.I)
_CAME = re.compile(r"\b(?:sud+[ea]?n\w*|woke|went|this (?:morning|am))\b", re.I)
_BEFORE = re.compile(r"(?<=\w)\)?\s+\(?(?=(?:h/?o|hx|history of|prior|previous|stable|works (?:in|at|with|for))\b(?!\s*$))", re.I)      # "sudden vision loss OD hx diabetes": the history begins a part of its own
_AND_NOW = re.compile(r"(\b(?:(?:h/?o|hx|histor\w+|prior|previous)(?: of)?(?: (?!of\b|with\b|and\b|now\b|has\b|lost\b|see|sud|sev|acute|new\b)\w+){1,4}|(?:for|x|\d+) (?:\w+ )?(?:years?|yrs?|months?)|(?:years?|yrs?|months?) ago|stable)) (?:until |til |pt )?(?=(?:with|now|has|lost|sees|seeing|says|sud+[ea]?n\w*|severe|excruciating|and (?:now|sees|has))\b)", re.I)
_FROM_ER = re.compile(r"\s*(?:er|ed|hospital|urgent care) (?:f/?u|follow)", re.I)
_NO_GLASSES = re.compile(r"\b(?:lost|broke\w*|ran over|out of|forgot|failed)\b.*\b(?:glasses|readers|contacts?|dmv)\b|\bnew (?:contacts?|glasses|readers)\b|\bglasses (?:\w+ )?(?:broke\w*|lost)\b", re.I)
_ERRAND_TODAY = re.compile(r"\b(?:seen|appt|appointment|come in|came in|here|visit|exam|check\w*|glasses|refill|work(?:ed)?[ -]in|post ?-?op) (?:for |on )?(?:(?!since\b)\w+ )?(?:today|now|this (?:morning|afternoon|am|pm))\b|\b(?:\d+|one|two|three)[ -]?(?:d|days?|wks?|weeks?)[ -](?:po|post ?-?op\w*)\b|\bpod ?\d\b|\bpost ?-?op day ?\d\b", re.I)
_DONE = r"(?:surger\w*|sx|operation|inj|inject\w*|shots?|cirugia|laser|phaco|cataracts?|vitrectomy|trab\w*|implant|transplant|eylea|avastin|vabysmo|lucentis|prk|lasik|ds[ae]*k|dmek|ppv|ce/?iol|yag)"
_OPERATED = re.compile(rf"\b(?:pod ?\d|post ?-?op|(?:s/p|after|since|following|had|got|post|despues de) (?:\w+ ){{0,3}}{_DONE}|{_DONE} (?:o[dsu] )?(?:yesterday|(?:last|on|this) \w+|\w+ (?:days?|weeks?|wks?) ago|(?:mon|tues?|wed(?:nes)?|thu(?:rs?)?|fri|sat(?:ur)?|sun)(?:day)?)|operated eye|\d ?(?:d|days?|wks?|weeks?) po)\b", re.I)


def strongest(text: str | None, treated: bool = False) -> list[str]:
    """The reasons for which this patient, who is here, goes before everybody else; [] = they keep their place. text: the reason of the visit, or what was said on the phone; treated: an injection or operation lately."""
    text = said = re.sub(r"\bx(?=\d)", "x ", _tidy(text), flags=re.I)
    after = treated or bool(_OPERATED.search(text)) and not re.search(r"\b(?:years?|yrs?|months?|mos?)\b", text, re.I)
    if _CHECK_ME.search(text) and not re.search(r"\bsud", text, re.I) and not _LATE.search(text) and not _SEVERE.search(text) and not _EITHER_EYE.search(text) and not re.search(r"\b(?:her|him) (?:checked|seen)\b", text, re.I):
        text = _THEIRS.sub(" ", text)
    text = _PLAIN.sub(" ", _SAID_NO.sub(" ", _DENIED.sub(" ", text)))
    text = _ERRAND_TODAY.sub(" ", text if _CAME.search(text) else _SETTLED.sub(" ", text))
    # "f/u retinal tear laser", "had sudden vision loss last year": a part that tells of a follow-up or of the past counts only with something of today in it
    text = " , ".join(p for p in re.split(r"[,.;:]\s+|\s+(?=(?:but|now)\s)", _BEFORE.sub(" , ", _ROUTINE.sub(" ", _AND_NOW.sub(r"\1 , ", text)))) if (not _AGAIN.search(p) or _ABRUPT.search(p) or _LATE.search(p) or _SEVERE.search(p) or _FROM_ER.match(p) or _WHOLE_LOSS.search(p) and _EITHER_EYE.search(p) or _CURTAIN.search(p)) and (not _WAS.search(p) or _LATE.search(p) or re.search(r"\bs/p\b", p, re.I) and (_ABRUPT.search(p) or _SEVERE.search(p))))
    found, abrupt, severe = set(_found(text)), bool(_ABRUPT.search(text)), bool(_SEVERE.search(text))
    sudden, worse, new = abrupt or bool(_LATE.search(text)), bool(re.search(r"\b(?:wors\w*|(?:in|de)creas\w*|dropped|down)\b", text, re.I)), bool(_NEW_ONE.search(text))
    whole, lost, eye = "loss of vision" in found, _WHOLE_LOSS.search(text), _EITHER_EYE.search(text)
    # poor vision that is known for long; but a glaucoma patient who "lost vision" or "cannot see out of" an eye is news
    fresh = not (_LONG_KNOWN.search(re.sub(r"\b(?:glaucoma|amd|macular)\b" if not after else r"\b(?:glaucoma|amd|macular|cataracts?)\b", " ", text, flags=re.I) if _OUT_OF.search(text) else text) or re.search(r"\b(?:good eye|one[- ]eyed|annual|yearly)\b", said, re.I))
    changed = not whole and "vision" in found and "double vision" not in found and (abrupt or after and (worse or sudden and "pain" in found))
    out = [n for n, yes in (
        ("loss of vision", whole and (abrupt or eye or not _NO_GLASSES.search(text)) and (
            sudden or "pain" in found or _TEMPLE.search(text) or severe and "headache" in found or after and worse
            or lost and ("red or bleeding" in found or fresh and (after or eye or re.search(r"\b(?:both eyes|ou|(?:last|this|past) (?:week|wk))\b", text, re.I))))),
        ("change in vision", changed), ("a curtain or shadow", (sudden or after or new or found & {"flashes", "floaters"} or _CURTAIN.search(text)) and "a curtain or shadow" in found), ("flashes", (sudden or new) and "flashes" in found and not re.search(r"\bmigraines?\b.*zig|zig.*\bmigraines?\b", text, re.I)),
        ("floaters", (sudden or after) and _MANY.search(text) and "floaters" in found), ("the pupil or the lid", sudden and _THIRD.search(text)), ("discharge or infection", after and _LEAKS.search(text)),
        ("double vision", (sudden or new) and "double vision" in found), ("pain", "pain" in found and not re.search(r"\b(?:styes?|sty|chalazion|(?:terrible|bad|from|seasonal) allerg\w*)\b", text, re.I) and (severe or whole or changed or "halos" in found or treated and not re.search(r"\b(?:discomfort|uncomfortable)\b", text, re.I) or after and (sudden or worse or "red or bleeding" in found))),
        ("feels ill", _VOMITS.search(text) and (found & {"pain", "red or bleeding", "halos", "loss of vision", "double vision"} or "vision" in found and (sudden or not re.search(r"\bnause", text, re.I))) or re.search(r"(?<!hay )\bfever", text, re.I) and "swelling" in found),
        ("an injury or something in the eye", _CHEMICAL.search(text) and _BURNT.search(text) and (_THE_EYE.search(text) or "an injury or something in the eye" in found) or _THE_EYE.search(text) and (_SHARP.search(text) or (sudden or found & {"red or bleeding", "swelling"}) and _BLOW.search(text) and not _MILD.search(text))),
        ("an eye emergency by name", _NAMED.search(text) or _TEMPLE.search(text) and "vision" in found or sudden and re.search(r"(?-i:\bVH\b)|\bvit\w* h[ae]*m", text, re.I))) if yes]
    return out
