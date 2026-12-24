"""Which words of a phone call put it first on the doctors' lists (app/calls.py).

BEFORE REAL USE AN EYE DOCTOR MUST CONFIRM THIS LIST. It is ours, made from published lists of what an eye clinic must see the same day: the telephone
screening guideline of the American Academy of Ophthalmology (emergent and urgent: sudden loss of vision, pain, new flashes, floaters or a shadow, double
vision, injury, chemicals, trouble after an operation, a red eye with contact lenses, light sensitivity), the emergency triage key of the Canadian
Association of Optometrists, and hospital leaflets on what to watch for after an injection (pain, redness, worse vision).

The words only sort. They are read generously: a word that may mean trouble counts, whatever stands around it ("no pain" is the one thing that takes a word
away, and only where nothing else can be meant). A call that says nothing worrying still reaches the doctor, further down; and whoever is on the phone can
always put it first by hand. Nothing here says that a call can wait.
"""
import re

# What is shown as the reason -> the words. `quiet`: common in the reason of an ordinary booking ("blurry near vision, new glasses"), where the patient is
# coming anyway: there it counts only beside a word of haste (_HASTE). In a call it always counts.
_W = [
    ("pain", False, r"pains?|painful\w*|hurt\w*|ach(?:e|es|ed|ing|y)|sore(?:ness)?|throb\w*|stabb\w+|agony|excruciating|tender\w*|discomfort|uncomfortable|pressure (?:\w+ ){0,2}(?:behind|in|around|on) (?:\w+ ){0,2}eyes?"),
    ("burning", True, r"burn(?:s|ed|ing|t)?|sting(?:s|ing)?|stung"),
    ("loss of vision", False, r"(?:lo(?:st|sing|ses?|ss)|gone|going|no|without|zero) (?:\w+ ){0,4}(?:vision|sight|eyesight)|(?:vision|sight|eyesight) (?:\w+ ){0,3}(?:lo(?:st|ss)|gone|going|out|away|drop\w*|fail\w*)|blind(?:ed|ness)?(?! spots? test)|went (?:black|dark|blank|white|gr[ae]y)|"
     r"black(?:ed)?[ -]?out|(?:every|any)thing (?:is |went |looks )?(?:black|dark|gr[ae]y|white)|dark(?:ness)?|dim(?:mer|med|ming)?|"
     r"(?:can ?no|can|could|does ?n|do ?n|is ?n|not able to|unable to|cannot|can ?t|cant)['’ ]?t? (?:\w+ ){0,2}(?:see|read)(?:ing)?\b(?!(?: (?:you|him|her|us|anyone|anybody|the doctor|the dr|a doctor|dr|doctor|until)\b))|"
     r"(?:not|stopped|barely|hardly|trouble|difficulty|problems?|hard time|hard to|struggl\w+) (?:\w+ ){0,2}(?:seeing|see|reading)\b(?!(?: (?:you|the doctor|dr|doctor)\b))|sees? (?:nothing|only|less|poorly|badly)"),
    ("vision", True, r"blur\w*|fogg?y|fogged|cloud(?:y|ed|ing)|haz[ey]\w*|fuzzy|film|smear\w*|(?:vision|sight|eyesight)(?! (?:insurance|plan|service|benefits?|coverage|care|test|exam|center|works|screening|therapy|source))|see(?:s|ing)? (?:\w+ ){0,3}(?:worse|different\w*)"),
    ("flashes", False, r"flash(?:es|ing|ed)?|lightning|sparkl\w*|sparks?|strobe\w*|zig ?zags?|shimmer\w*|(?:arcs?|streaks?) of light|lights? (?:streaks?|in (?:my|his|her|the|their))"),
    ("floaters", False, r"float\w*|cob ?webs?|(?:black|dark|gr[ae]y|new|moving|blind|red|big|large|little|small|many|lots of|see\w*) (?:\w+ )?(?:spots?|dots?|specks?|strings?|bugs?|hairs?|flies|lines?|blobs?)|spots? in (?:\w+ )?(?:vision|sight|eyes?)|gnats?|soot|pepper|smok[ey]\w*"),
    ("a curtain or shadow", False, r"curtains?|shad(?:ow|e|es|ed)\w*|veil|shutters?|missing (?:\w+ ){0,3}(?:vision|part|area|half)|half (?:of |the |my |his |her )*(?:\w+ )?(?:vision|sight|field)|side vision|tunnel"),
    ("wavy or distorted", False, r"wav(?:y|es|ing)|distort\w*|crooked|warped|bent|bending|amsler"),
    ("double vision", False, r"doubl(?:e|ed|ing)(?! check\w*| book\w*| dose\w*)|diplopia|seeing (?:two|2)\b|(?:two|2) of every\w*"),
    ("red or bleeding", False, r"red(?:dish|dened|der|ness)?|blood ?shot|bloody|bleed\w*|bled|blood(?! (?:pressure|sugar|test\w*|work|draw|thinners?|glucose|type|lab\w*))|pink ?eyes?|pink|hemorr?h?ag\w*|haemorrhag\w*|hyphema"),
    ("swelling", False, r"sw[eo]ll?\w*|puffy|puffed|bulg\w*|(?:eye|lid)\w* (?:is |are )?(?:shut|closed|stuck|glued)|(?:can ?no|can|wo|will no)['’ ]?t open"),
    ("discharge or infection", False, r"discharg\w*|pus\w*|infect\w*|goop\w*|gunk\w*|gooey|oozing|ooz\w*|mattery|mattering|matted|crust\w*|sticky|leak\w*|ulcers?|abscess\w*|shingles|zoster|herpes|endophthalmitis|keratitis|uveitis|iritis|cellulitis"),
    ("light hurts", False, r"photophob\w*|(?:light|sun|bright)\w* (?:\w+ ){0,3}(?:sensitiv\w*|bother\w*|hurt\w*)|sensitiv\w* (?:\w+ ){0,2}(?:light|sun)\w*|(?:can ?no|can)['’ ]?t (?:stand|bear|take|tolerate) (?:\w+ )?(?:light|sun)\w*"),
    ("halos", True, r"halos?|haloes|rainbows?|rings? around|glare"),
    ("an injury or something in the eye", False, r"hit|hits|injur\w*|punch\w*|pok(?:e|ed|ing)|scratch\w*|scrap(?:e|ed)|cut|stab\w*|pierc\w*|trauma\w*|accidents?|crash\w*|fell|fall|fallen|falls|struck|kicked|elbow\w*|black eye|foreign bod\w*|"
     r"(?:something|metal|glass|wood|sand|dirt|dust|splinter|debris|sawdust|sliver|piece|glue|paint|soap|shampoo|bleach|cleaner|perfume|spray\w*|cream|sanitizer|gasoline|oil) (?:\w+ ){0,4}(?:in|into|inside|on|got) (?:\w+ ){0,3}(?:eyes?|there)|"
     r"(?:feels?|felt|feeling) (?:\w+ ){0,3}(?:something|sand\w*|grit\w*|scratchy|rough|glass|foreign)|gritty|stuck (?:in|on|under|behind)|chemicals?|bleach|acid|ammonia|lye|drain cleaner|super ?glue|splash\w*|fireworks?|weld\w*|laser pointer|airbag|assault\w*|dog bite|bit(?:ten)?|contacts? (?:\w+ ){0,3}(?:stuck|lost|torn|ripped|won'?t come out)|overnight (?:\w+ )?contacts?|(?:slept|sleeping) (?:\w+ )?(?:in|with) (?:\w+ )?contacts?"),
    ("the pupil or the lid", False, r"pupils?|droop\w*|ptosis|(?:eye|lid)\w* (?:\w+ ){0,3}(?:bigger|larger|turn\w*|cross\w*|drift\w*)|white spot"),
    ("feels ill", False, r"headaches?|migraines?|head hurts|nause\w*|vomit\w*|threw up|throwing up|sick to|dizz\w*|faint\w*|passed out|numb\w*|tingl\w*|weak(?:ness)?|slur\w*|stroke|confus\w*|jaw|scalp|fever\w*|chills|rash\w*|hives|chest|(?:can ?no|can)['’ ]?t breathe|breath\w*|heart|"
     r"(?:allergic|bad|a) reaction|reaction to|allergic to|pass(?:ing)? out"),
    ("after an operation or injection", True, r"(?:after|since|following|post|had|got|from|ago) (?:\w+ ){0,5}(?:surger\w*|operation|operated|procedure|inject\w*|shots?|laser\w*|cataracts?|transplant|implant|block|stitch\w*|sutures?)|(?:surger\w*|operation|operated|procedure|inject\w*|shots?|laser\w*|stitch\w*) (?:\w+ ){0,5}"
     r"(?:ago|yesterday|today|last|this (?:morning|week)|on (?:mon|tues|wednes|thurs|fri|satur|sun)\w*)|post ?-?op(?:erative)?(?! (?:visit|appointment|appt|check\w*|day|week|month|follow\w*|exam|drops?|instruct\w*))"),
    ("sudden or getting worse", False, r"wors\w*|not (?:getting |any |much )*better|no better|not improv\w*|not (?:helping|working)|does ?n['’ ]?t (?:help|work)|spread\w*|emergenc\w*|urgen\w*|right away|asap|immediately|hospital|\ber\b|911|scared|worried|panick?\w*|sudden\w*|all of a sudden|severe\w*|terrible|horrible|awful|unbearable|bad"),
]
_HASTE = re.compile(r"\b(?:sudden\w*|today|yesterday|tonight|overnight|last night|this (?:morning|week|weekend|afternoon)|since|woke|just|now|new|started|acute\w*|quick\w*|rapid\w*|hours?|days?|few|worse\w*|worsen\w*)\b", re.I)
WORRYING = [(name, quiet, re.compile(rf"(?<![\w'’])(?:{rx})(?!\w)", re.I)) for name, quiet, rx in _W]

# One letter wrong, missing, doubled or swapped in a long word is still that word: the desk types while the patient talks. Only words that no ordinary word is that close to.
_LONG = {"painful": "pain", "headache": "feels ill", "floaters": "floaters", "floater": "floaters", "flashes": "flashes", "flashing": "flashes", "curtain": "a curtain or shadow", "shadow": "a curtain or shadow", "blurry": "vision",
         "blurred": "vision", "swollen": "swelling", "swelling": "swelling", "bleeding": "red or bleeding", "redness": "red or bleeding", "infection": "discharge or infection", "infected": "discharge or infection", "discharge": "discharge or infection",
         "distorted": "wavy or distorted", "suddenly": "sudden or getting worse", "sudden": "sudden or getting worse", "scratched": "an injury or something in the eye", "chemical": "an injury or something in the eye", "vision": "vision", "eyesight": "vision", "lightning": "flashes"}
_NOT = {"visions", "discharged", "flushes", "flushing", "flasher", "injection", "injected", "swelled", "fashion", "floated", "certain", "certainly", "visit", "version", "mission", "division", "slashing", "bidding", "breeding", "feeding", "reading", "needing"}

# "No pain", "denies flashes or floaters", and nothing after it: the words are said to be absent. No comma list: in "no pain, vision loss" the second half is news.
_S = r"(?:eye )?pain|redness|flash(?:es|ing(?: lights?)?)|floaters?|(?:loss of vision|vision (?:loss|changes?)|change in vision)|swelling|discharge|headaches?|double vision|light sensitivity|injur(?:y|ies)|curtain|shadows?|bleeding|fever"
_ABSENT = re.compile(rf"(?:^|(?<=[.;,]))\s*(?:and |but |the patient |patient |pt |she |he |they )?(?:has |have |having |reports |there is )?(?:no|denies(?: any)?|denied(?: any)?|not any)\s+(?:new |any )?(?:{_S})(?:\s*(?:, ?no|, ?or|/|or|nor)\s+(?:new |any )?(?:{_S}))*(?: at all| today| right now)?\s*(?=[.;,]|$)", re.I)


def _near(word: str, right: str) -> bool:
    """One slip of the finger apart."""
    if abs(len(word) - len(right)) > 1:
        return False
    i = next((n for n, (a, b) in enumerate(zip(word, right)) if a != b), min(len(word), len(right)))
    a, b = word[i:], right[i:]
    return a[1:] == b or a == b[1:] or a[1:] == b[1:] or len(a) > 1 and a[:2] == b[1::-1] and a[2:] == b[2:]


def worrying(text: str | None, booked: bool = False) -> list[str]:
    """The reasons, in the order of the list above; [] = nothing in the words. booked: the reason of an appointment that is being made."""
    text = _ABSENT.sub(" ", " ".join((text or "").split()))
    found = {name: quiet for name, quiet, rx in WORRYING if rx.search(text)}
    for w in re.findall(r"[a-z]{6,}", text.lower()):
        if w not in _NOT:
            for right, name in _LONG.items():
                if w != right and _near(w, right):      # the word itself was read above, with what stands around it
                    found.setdefault(name, name == "vision")
    if booked and all(found.values()) and not _HASTE.search(text):
        return []
    return [name for name, *_ in WORRYING if name in found and not (name == "vision" and "loss of vision" in found)]


# After an injection, a laser or an operation any complaint may be the one that costs the eye. So for some days after a treatment on the chart a call is only
# ordinary when every word in it is known to be about something else (the drops, a booking, papers).
_OFFICE = set("""a an the and or of for to in on at by with from as is are was be been am it its this that these those my her his their your our she he they we you i me him them who
patient pt mom mother dad father wife husband son daughter called calls call calling caller asks asked asking ask wants want wanted would like likes needs need needed please pls thanks thank can could will let know if when what
where which how about back more another one two three new next again also still only just left out ran run running low almost all
refill refills refilled drop drops eyedrops eyedrop bottle bottles prescription prescriptions rx medicine medicines medication medications meds pharmacy pharmacist walgreens cvs walmart kroger costco heb tom thumb send sent resend fax faxed
latanoprost timolol dorzolamide brimonidine travoprost bimatoprost lumigan xalatan cosopt combigan alphagan prednisolone restasis cyclosporine xiidra tears artificial
appointment appointments appt appts reschedule rescheduled schedule scheduled cancel cancelled move moved change changed time times date day days week weeks month months earlier later sooner confirm confirmed morning afternoon
monday tuesday wednesday thursday friday saturday sunday tomorrow today january february march april may june july august september october november december am pm
glasses contact contacts lens lenses order ordered ready pick picked up copy copies records record form forms letter letters note school work insurance card bill billing statement payment pay paid balance cost costs price
office number phone address updated update doctor dr question questions message once twice daily night bedtime supply""".split())


def only_office(text: str) -> bool:
    """Is every word of the call known to be about drops, bookings or papers?"""
    return all(w in _OFFICE or w.isdigit() for w in re.findall(r"[^\W_]+", text.lower()))
