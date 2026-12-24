"""Which words of a phone call put it first on the doctors' lists (app/calls.py).

BEFORE REAL USE AN EYE DOCTOR MUST CONFIRM THIS LIST. It is ours, made from published lists of what an eye clinic must see the same day: the telephone
screening guideline of the American Academy of Ophthalmology (emergent and urgent: sudden loss of vision, pain, new flashes, floaters or a shadow, double
vision, injury, chemicals, trouble after an operation, a red eye with contact lenses, light sensitivity), the emergency triage key of the Canadian
Association of Optometrists, and hospital leaflets on what to watch for after an injection (pain, redness, worse vision).

No list of bad words is ever complete: a reviewer wrote 670 urgent calls and the first version knew 45 in 100 of them ("top half of what she sees is not
there"). So it is the other way round, too: a call is ordinary only when EVERY word in it is known to be about drops, bookings or papers (_OFFICE). Everything
else goes first as "not clear", unless whoever is on the phone reads it again and says that nothing is wrong with the eye. The bad words say why, and only a
call without one can be put back. To make fewer ordinary calls "not clear", add harmless words to _OFFICE; never relax the rule.
The reason of a booking is read by the bad words alone: that patient is coming, and "cataract evaluation" is nobody's emergency.
"""
import re

# What is shown as the reason -> the words. `quiet`: common in the reason of an ordinary booking ("blurry near vision, new glasses"), where the patient is
# coming anyway: there it counts only beside a word of haste (_HASTE). In a call it always counts.
_W = [
    ("pain", False, r"pains?|pian|paim|duele\w*|dolor|killing (?:me|him|her)|[7-9]/10|10/10|knife|bruised|aching|achey|painful\w*|hurt\w*|ach(?:e|es|ed|ing|y)|sore(?:ness)?|throb\w*|stabb\w+|agony|excruciating|tender\w*|discomfort|uncomfortable|pressure (?:\w+ ){0,2}(?:behind|in|around|on) (?:\w+ ){0,2}eyes?"),
    ("burning", True, r"burn(?:s|ed|ing|t)?|sting(?:s|ing)?|stung"),
    ("loss of vision", False, r"no (?:puedo |puede )?(?:veo|ve|ver)\b|(?:20/\d+|went|gone) to nothing|va (?:\w+ )?dropp?\w*|(?:vision|sight|va|v\.a\.) (?:is |has )?down|(?:de|re)creased (?:vision|va|sight)|(?:dec|decr|\u2193) ?(?:vision|va)|(?:lo(?:st|ss)|loss) (?:\w+ ){0,3}va|vl o[dsu]|(?:not|isn|n|aint|no)['\u2019 ]?t? work\w*(?= since| today|$)|(?:eyes?|vision|sight|it) (?:went|goes|keeps going|has gone) (?:out|away|blank)|"
     r"(?:lo(?:st|sing|ses?|ss)|gone|going|no|without|zero) (?:\w+ ){0,4}(?:vision|sight|eyesight)|(?:vision|sight|eyesight) (?:\w+ ){0,3}(?:lo(?:st|ss)|gone|going|out|away|drop\w*|fail\w*)|blind(?:ed|ness)?(?! spots? test)|went (?:black|dark|blank|white|gr[ae]y)|"
     r"black(?:ed)?[ -]?out|(?:every|any)thing (?:is |went |looks )?(?:black|dark|gr[ae]y|white)|dark(?:ness)?|dim(?:mer|med|ming)?|"
     r"(?:can ?no|can|could|does ?n|do ?n|is ?n|not able to|unable to|cannot|can ?t|cant)['’ ]?t? (?:\w+ ){0,2}(?:see|read)(?:ing)?\b(?!(?: (?:you|him|her|us|anyone|anybody|the doctor|the dr|a doctor|dr|doctor|until)\b))|"
     r"(?:not|stopped|barely|hardly|trouble|difficulty|problems?|hard time|hard to|struggl\w+) (?:\w+ ){0,2}(?:seeing|see|reading)\b(?!(?: (?:you|the doctor|dr|doctor)\b))|sees? (?:nothing|only|less|poorly|badly)"),
    ("vision", True, r"blur\w*|borros\w*|milky|(?:can ?no|can|wo|will no|could ?n|does ?n)['\u2019 ]?t (?:focus|make out)|cannot (?:focus|make out)|out of focus|smudg\w*|vaseline|(?:washed|faded?) out|fad(?:ed|es|ing)|vision change|fogg?y|fogged|cloud(?:y|ed|ing)|haz[ey]\w*|fuzzy|film|smear\w*|(?:vision|sight|eyesight)(?! (?:insurance|plan|service|benefits?|coverage|care|test|exam|center|works|screening|therapy|source))|see(?:s|ing)? (?:\w+ ){0,3}(?:worse|different\w*)"),
    ("flashes", False, r"flash(?:es|ing|ed)?|lightning|sparkl\w*|sparks?|strobe\w*|zig ?zags?|shimmer\w*|(?:arcs?|streaks?) of light|lights? (?:streaks?|in (?:my|his|her|the|their))"),
    ("floaters", False, r"float\w*|cob ?webs?|(?:black|dark|gr[ae]y|new|moving|blind|red|big|large|little|small|many|lots of|see\w*) (?:\w+ )?(?:spots?|dots?|specks?|strings?|bugs?|hairs?|flies|lines?|blobs?)|spots? in (?:\w+ )?(?:vision|sight|eyes?)|gnats?|moscas|manchas|squiggl\w*|tadpoles?|soot|pepper|smok[ey]\w*"),
    ("a curtain or shadow", False, r"curtains?|shad(?:ow|e|es|ed)\w*|veil|shutters?|missing (?:\w+ ){0,3}(?:vision|part|area|half)|bump(?:s|ed|ing) into|hole in (?:\w+ ){0,4}(?:vision|sight|middle|center|looking)|missing (?:the )?(?:middle|center|letters)|half (?:of |the |my |his |her )*(?:\w+ )?(?:vision|sight|field)|side vision|tunnel"),
    ("wavy or distorted", False, r"wav(?:y|es|ing)|distort\w*|crooked|warped|bent|bending|amsler"),
    ("double vision", False, r"doubl(?:e|ed|ing)(?! check\w*| book\w*| dose\w*)|diplopia|seeing (?:two|2)\b|(?:two|2) of every\w*"),
    ("red or bleeding", False, r"roj[oa]|red(?:dish|dened|der|ness)?|blood ?shot|bloody|bleed\w*|bled|blood(?! (?:pressure|sugar|test\w*|work|draw|thinners?|glucose|type|lab\w*))|pink ?eyes?|pink|hemorr?h?ag\w*|haemorrhag\w*|hyphema"),
    ("swelling", False, r"hinchad[oa]|stye|sty|bumps? on|sw[eo]ll?\w*|puffy|puffed|bulg\w*|(?:eye|lid)\w* (?:is |are )?(?:shut|closed|stuck|glued)|(?:can ?no|can|wo|will no)['’ ]?t open"),
    ("discharge or infection", False, r"discharg\w*|pus\w*|infect\w*|goop\w*|gunk\w*|gooey|oozing|ooz\w*|mattery|mattering|matted|crust\w*|sticky|leak\w*|ulcers?|abscess\w*|shingles|zoster|herpes|endophthalmitis|keratitis|uveitis|iritis|cellulitis"),
    ("light hurts", False, r"photophob\w*|(?:light|sun|bright)\w* (?:\w+ ){0,3}(?:sensitiv\w*|bother\w*|hurt\w*)|sensitiv\w* (?:\w+ ){0,2}(?:light|sun)\w*|(?:can ?no|can)['’ ]?t (?:stand|bear|take|tolerate) (?:\w+ )?(?:light|sun)\w*"),
    ("halos", True, r"halos?|haloes|rainbows?|rings? around|glare"),
    ("an injury or something in the eye", False, r"golpe\w*|abras\w*|abraison|lacerat\w*|fractur\w*|rust(?:y)?|fbs?(?= |$)|f/b|irritat\w*|clawed|gouged|jabbed|branch|(?:chem\w*|alkali|acid) burn|wrong drops?|too (?:much|many) (?:\w+ )?(?:drops?|pills?|meds?|medicines?)|(?:ear drops?|cement|concrete|lime|clorox|windex|detergent|chlorine|pepper spray|grease|hair ?spray|hair dye|nail glue|super glue|hot sauce|jalape\u00f1o|jalapeno) (?:\w+ ){0,4}(?:in|into|on) (?:\w+ ){0,3}(?:eyes?|os|od|ou|face)|tripped|slipped|hit|hits|injur\w*|punch\w*|pok(?:e|ed|ing)|scratch\w*|scrap(?:e|ed)|cut|stab\w*|pierc\w*|trauma\w*|accidents?|crash\w*|fell|fall|fallen|falls|struck|kicked|elbow\w*|black eye|foreign bod\w*|"
     r"(?:something|metal|glass|wood|sand|dirt|dust|splinter|debris|sawdust|sliver|piece|glue|paint|soap|shampoo|bleach|cleaner|perfume|spray\w*|cream|sanitizer|gasoline|oil) (?:\w+ ){0,4}(?:in|into|inside|on|got) (?:\w+ ){0,3}(?:eyes?|there)|"
     r"(?:feels?|felt|feeling) (?:\w+ ){0,3}(?:something|sand\w*|grit\w*|scratchy|rough|glass|foreign)|gritty|stuck (?:in|on|under|behind)|chemicals?|bleach|acid|ammonia|lye|drain cleaner|super ?glue|splash\w*|fireworks?|weld\w*|laser pointer|airbag|assault\w*|dog bite|bit(?:ten)?|contacts? (?:\w+ ){0,3}(?:stuck|lost|torn|ripped|won'?t come out)|overnight (?:\w+ )?contacts?|(?:slept|sleeping) (?:\w+ )?(?:in|with) (?:\w+ )?contacts?"),
    ("the pupil or the lid", False, r"nystagmus|(?:white|yellow|red) (?:reflex|glow)|leu[ck]ocoria|eye turned|crossed eyes|pupils?|droop\w*|ptosis|(?:eye|lid)\w* (?:\w+ ){0,3}(?:bigger|larger|turn\w*|cross\w*|drift\w*)|white spot"),
    ("headache", True, r"headaches?|migraines?|ha"),
    ("feels ill", False, r"head hurts|wheez\w*|short(?:ness)? of breath|sob|light ?headed|puking|throat|itchy all over|nause\w*|vomit\w*|threw up|throwing up|sick to|dizz\w*|faint\w*|passed out|numb|numbness|tingl\w*|weak(?:ness)?|slur\w*|stroke|confus\w*|jaw|scalp|fever\w*|chills|rash\w*|hives|chest|(?:can ?no|can)['’ ]?t breathe|breath\w*|heart|"
     r"(?:allergic|bad|a) reaction|reaction to|allergic to|pass(?:ing)? out"),
    ("after an operation or injection", True, r"(?:after|since|following|post|had|got|from|ago) (?:\w+ ){0,5}(?:surger\w*|operation|operated|procedure|inject\w*|shots?|laser\w*|cataracts?|transplant|implant|block|stitch\w*|sutures?)|(?:surger\w*|operation|operated|procedure|inject\w*|shots?|laser\w*|stitch\w*) (?:\w+ ){0,5}"
     r"(?:ago|yesterday|today|last|this (?:morning|week)|on (?:mon|tues|wednes|thurs|fri|satur|sun)\w*)|post ?-?op(?:erative)?(?! (?:visit|appointment|appt|check\w*|day|week|month|follow\w*|exam|drops?|instruct\w*))"),
    ("an eye emergency by name", False, r"(?-i:RD)|rd o[dsu]|(?:retina\w*|vitreous) (?:tears?|detach\w*|breaks?|holes?)|(?:torn|detached) retina|tears? in (?:\w+ )?retina|detachments?|macular holes?|(?-i:PVD)|gca|giant cell|(?:temporal )?arteritis|angle closure|closed angles?|narrow angle attack|"
     r"[bc]r[av]o|(?:vein|artery|venous|arterial) occlusion|papill?edema|disc (?:edema|swelling)|optic neuritis|hypopyon|nvg|neovascular glaucoma|(?:open|ruptured) globe|globe rupture|tumou?rs?|melanoma|new (?:onset |dx )?wet (?:amd|macular)|wet (?:amd|macular) (?:\w+ )?new|new cnv|"
     r"(?:iop|pressures?|tension) (?:\w+ ){0,4}(?:[3-9]\d)(?!\d|/)|(?<!blood )pressure (?:is |was |too |very |really )*(?:high|up)|high (?:eye )?pressures?|iop (?:high|up)|spikes?"),
    ("something is wrong", False, r"(?:eyes?|vision|sight) (?:\w+ ){0,3}(?:problems?|trouble|funny|weird|strange|odd|wrong|not right|not good)|(?:problems?|trouble|something) (?:\w+ ){0,3}(?:with|in|w) (?:\w+ ){0,2}eyes?|something(?:['\u2019]?s| is)? (?:wrong|not right|off)|(?:not|n['\u2019]?t) (?:feel |look |seem )?right|problem visit|lens (?:\w+ )?(?:moved|out|off|slipped|shifted|dislocated|fell)"),
    ("sudden or getting worse", False, r"getting wrose|flar(?:e|es|ed|ing)|acting up|same day|work[ -]?in|walk[ -]?in|(?:can ?no|can)['\u2019 ]?t wait|cannot wait|(?:needs?|wants?|must|has) (?:\w+ ){0,2}(?:seen|doctor|dr|appointment|appt|come in) (?:\w+ ){0,2}(?:today|now|tonight)|wors\w*|not (?:getting |any |much )*better|no better|not improv\w*|not (?:help|work)\w*|(?:do|does|did|are|is) ?n['’ ]?t (?:help|work)\w*|no change|(?:still|is|are) (?:the )?same|came back|(?:is|it['’]?s) back(?! (?:in|to|from)\b)|getting more|(?:can ?no|can)['’ ]?t (?:take|stand|bear) (?:it|this)|call \w+ (?:back )?now|spread\w*|emergenc\w*|urgen\w*|right away|asap|immediately|hospital|\ber\b|911|scared|worried|panick?\w*|sudden\w*|all of a sudden|severe\w*|terrible|horrible|awful|unbearable|bad"),
]
_HASTE = re.compile(r"\b(?:sudden\w*|today|yesterday|tonight|overnight|last night|this (?:morning|week|weekend|afternoon)|since|woke|just|now|new|started|acute\w*|quick\w*|rapid\w*|hours?|days?|weeks?|wks?|after|s/p|mon(?:day)?|tues?(?:day)?|wed(?:nesday)?|thur?s?(?:day)?|fri(?:day)?|sat(?:urday)?|sun(?:day)?|few|worse\w*|worsen\w*)\b", re.I)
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

# Everyday expressions that only sound like trouble.
_PLAIN = re.compile(r"\b(?:(?:red|pink|yellow|white|blue|green|orange|purple|gr[ae]y|teal|black) (?:bottle )?(?:caps?|tops?)|fell (?:behind|asleep)|(?:in |this |next |use )(?:the )?fall(?! (?:down|off|on|and))|fall (?:appt|appointment|visit|recall|schedule)|black friday|blackout dates?|double[ -]?(?:check\w*|book\w*)|"
                    r"(?:heart|foot|skin|primary|retina|cornea|glaucoma|diabetes) (?:doctor|dr|medicines?|meds?|pills?)|bad (?:connection|weather|traffic)|weather (?:is )?bad|worried about (?:the )?(?:cost|price|bill|copay)|(?:pharmacy|pharmacist) (?:\w+ )?can ?['\u2019]?t read|"
                    r"(?:does|will|is) (?:it|(?:the )?(?:surgery|cataract surgery|injection|laser|shot|dilation)) (?:hurt|painful)|how painful (?:is|are)|blood ?(?:work|test)s?(?: results?)?|flu shot|covid (?:shot|vaccine)|"
                    r"(?:can ?no|can)['\u2019 ]?t (?:see|find|open|read) (?:\w+ )?(?:bill|portal|invoice|statement|email|text)s?|(?:bill|invoice|statement|charged?) (?:from|for) (?:\w+ ){0,3}(?:surgery|injections?|laser|visit)|vision (?:insurance|plan|coverage|benefits?)|"
                    r"(?<!not )(?<!n't )(?<!n’t )(?<!nt )(?:doing|feeling|going|feels?|all) (?:very |really |so )?(?:well|good|great|fine|ok|okay)|(?:lost|broken?|new|computer|blue light|reading|sun) (?:glasses|frames)|(?:glasses|frames) (?:frames )?(?:broke|broken|lost)|"
                    r"(?:order|reorder|trial|new|more) contact(?:s| lens(?:es)?)|contact lens(?:es)? (?=rx|orders?|trial|fitting|prescription|supply|exam)|out of (?:town|stock|the office|state)|(?:ran|run|running) out of (?:drops|refills|meds|medicine)|out of (?:drops|refills|meds|medicine)|"
                    r"post ?-?op (?:visit|appt|appointment|drops|instructions)|blood pressure (?:pills?|medicines?|meds?)|pressure check|visual fields?(?: test)?|field test|(?:insurance|address|pharmacy|(?:phone )?number|dose|plan) (?:has |was |is )?changed|half day|(?:large|small) print forms|"
                    r"(?:can|should|may|when can|when should) (?:i|he|she|they|pt|patient) (?:drive|go back to work|go to work)|(?:can ?no|can)['’ ]?t (?:see|make|come|keep) (?:the |her |his |to )?(?:dr|doctor|appt|appointment|it (?:to|for|on|today|tomorrow)|on|today|tomorrow)|"
                    r"drops? (?:in|for) (?:both|the|which|his|her|my|left|right)(?: left| right)? eyes?|(?:dr|doctor)\.? (?!and\b|or\b|for\b|because\b)(?!eyes?\b|left\b|right\b)[a-z]+)\b", re.I)

# In the reason of a booking: what the clinic knows already ("corneal ulcer f/u"), unless it is pain or lost vision, and what a pair of glasses is for.
_AGAIN = re.compile(r"[^,;.]*?\b(?:follow[ -]?ups?|f/?u|re-?checks?|recalls?)\b", re.I)
_ROUTINE = re.compile(r"\b(?:(?:trouble|difficulty|hard time|problems?|can ?['\u2019]?t|cannot|hard to) (?:seeing|see|reading|read|driving|drive)(?: (?:far|near|(?:up )?close|distance|(?:the )?board(?: at school)?|at night|small print|signs?|street signs))?(?=[,.;]|$| (?:and )?(?:wants?|needs?|new) )|(?:stitch(?:es)?|sutures?|lesion|tag) removal|"
                      r"blind spot test|amsler (?:grid )?(?:test|recheck)|pupil(?:lary)? (?:exam|distance|check)|(?:droopy|heavy) (?:eye)?lids?(?=.*consult)|(?:ptosis|blepharoplasty|floaters?(?: laser)?) (?:consult\w*|eval\w*)|dry eyes?,? (?:burning|gritty|sandy(?: feeling)?|stinging|irritat\w*))", re.I)
_ONE_EYE = re.compile(r"\b(?:o\.?[ds]|(?:left|right|one|l|r) eye)\b", re.I)
_AFTER = "after an operation or injection"
UNCLEAR = "not clear"


def _near(word: str, right: str) -> bool:
    """One slip of the finger apart."""
    if abs(len(word) - len(right)) > 1:
        return False
    i = next((n for n, (a, b) in enumerate(zip(word, right)) if a != b), min(len(word), len(right)))
    a, b = word[i:], right[i:]
    return a[1:] == b or a == b[1:] or a[1:] == b[1:] or len(a) > 1 and a[:2] == b[1::-1] and a[2:] == b[2:]


def worrying(text: str | None, booked: bool = False, treated: bool = False) -> list[str]:
    """The reasons, in the order of the list above; [] = nothing in the words. booked: the reason of an appointment that is being made; treated: of a patient who had an injection or an operation
    a short time ago, so that any complaint counts."""
    text = _PLAIN.sub(" ", _ABSENT.sub(" ", " ".join((text or "").split())))
    if booked:
        text = _ROUTINE.sub(" ", _AGAIN.sub(lambda m: m[0] if {"pain", "loss of vision"} & _found(m[0]).keys() or _WORSE.search(m[0]) else " ", text))
    found = _found(text)
    if booked and all(found.values()) and not (len(found) > 1 and _AFTER in found or found.keys() - {_AFTER} and (treated or _HASTE.search(text) or _ONE_EYE.search(text) and found.keys() & {"vision", "burning"})):
        return []
    if found.keys() == {_AFTER} and only_office(text, True):      # "had cataract surgery last year, wants glasses"
        return []
    return [name for name, *_ in WORRYING if name in found and not (name == "vision" and found.keys() & {"loss of vision", "double vision"})]


_WORSE = re.compile(r"\b(?:sudden\w*|new|now|today|yesterday|since|wors\w*|severe\w*|urgent\w*|emergenc\w*)\b", re.I)


def _found(text: str) -> dict[str, bool]:
    found = {name: quiet for name, quiet, rx in WORRYING if rx.search(text)}
    for w in re.findall(r"[a-z]{5,}", text.lower()):
        if w not in _NOT:
            for right, name in _LONG.items():
                if w != right and _near(w, right):      # the word itself was read above, with what stands around it
                    found.setdefault(name, name == "vision")
    return found


# After an injection, a laser or an operation any complaint may be the one that costs the eye; and without one, words nobody here knows may be anything. So a call is only ordinary when every word
# in it is known to be about something else (the drops, a booking, papers). NEVER put a word here that can say how an eye or a person feels, or what happened to them.
_OFFICE = set("""a an the and or of for to in on at by with from as is are was be been am it its this that these those my her his their your our she he we they you i me him them who w hers mine
patient pt mom mother mothers dad father wife husband son daughter called calls call calling caller asks asked asking ask wants want wanted would like likes needs need needed please pls thanks thank can could will let know if when what
where which how about back more another one two three new next again also still only just ran run running low almost all does do did has have had get gets got getting some any there here so yes no not dont hi hello then than too much many long
refill refills refilled drop drops eyedrops eyedrop bottle bottles prescription prescriptions rx medicine medicines medication medications meds pharmacy pharmacist pharmacies walgreens cvs walmart kroger costco heb tom thumb send sent resend fax faxed generic brand cheaper stock supply dose dosage sample samples
latanoprost timolol dorzolamide brimonidine travoprost bimatoprost lumigan xalatan cosopt combigan alphagan prednisolone restasis cyclosporine xiidra artificial vitamin vitamins areds eylea avastin vabysmo lucentis tylenol
appointment appointments appt appts reschedule rescheduled schedule scheduled scheduling book booked booking cancel canceled cancelled cancelling move change changing time times date dates day days week weeks month months year years yr mo earlier later late sooner early confirm confirming confirmed morning afternoon noon hours hour min mins minutes slot opening closed holiday
monday tuesday wednesday thursday friday saturday sunday mon tue tues wed thu thur thurs fri sat sun tomorrow today yesterday january february march april may june july august september october november december jan feb mar apr jun jul aug sep sept oct nov dec am pm
glasses contacts lenses frames order ordered orders reorder ready pick picked pickup up copy copies record records form forms paperwork letter letters note notes school work employer disability dmv insurance card bill billing billed statement payment payments pay paid balance cost costs price copay copays covered cover deductible medicare medicaid vsp aetna cigna humana prior auth authorization approval approved
office offices number numbers phone cell fax address email portal password reset text texted voicemail update updated updating doctor doctors dr drs nurse question questions message messages returning return returned returns missed miss once twice daily night bedtime name
result results test tests oct scan scans referral referrals refer referred status pcp primary care lab labs a1c report reports annual yearly routine exam exams checkup check recall postcard reminder driver ride wheelchair access parking interpreter translator spanish directions elevator open location travel vacation moving leave leaving
receive received receiving arrived come came coming go going bring talk speak spoke discuss options best use using take takes taking apply eat makeup swim shower online website computer measurement pd dilation dilated date available other first second last until before after because during between per every each times fyi happy says said say reports checking wondering regarding re see family member person people minor child children kid kids
never wont won't they they're someone home excuse dollars show wear diabetic consult botox safe pill pills ins empty stairs list lists question thank house address street road receipt receipts signature sign signed online app link website username code codes statement claim claims status dispensed count""".split())
_ABOUT = set("surgery surgeries laser injection injections shot shots operation procedure cataract cataracts glaucoma dilate dilation covid flu".split())      # not in the weeks after one
_EYE = re.compile(r"\b(?:dry )?eyes? (?=(?:drops?|exams?|appointments?|appts?|doctors?|drs?|glasses|medicines?|meds?|check|checkup|clinic|office|test|vitamins?|surgery)\b)", re.I)


def only_office(text: str, about: bool = False) -> bool:
    """Is every word of the call known to be about drops, bookings or papers? about: an operation or a treatment may be spoken of, too."""
    text = _EYE.sub(" ", _PLAIN.sub(" ", _ABSENT.sub(" ", " ".join(text.split()))))
    return all(w in _OFFICE or about and w in _ABOUT or w[0].isdigit() for w in re.findall(r"[^\W_]+(?:['\u2019][^\W_]+)?", text.lower()))
