"""The lines of the plan that nobody is told about: "CT orbits now", "Send to the emergency room", "Genetic testing".

Why: signing turns prescriptions, orders, return visits and letters into work for somebody. Anything else in the plan stayed words, and nobody was asked or told
(25 of 40 ordinary plan sentences, an open globe's "Send to the emergency room now" among them). A longer list of tests would only move the edge.

questions() goes through every part of the plan instead. _wanted() keeps the parts somebody has to do; what is on the list of orders, among the codes, booked as a
return visit, written as a letter or asked about by another check is taken off; the rest is ONE question with one line each. A press makes it an order, and signing
makes that a task the way it always did.

taken() is the one thing written down without a question: a biopsy or culture taken here today gets the order "Result of the biopsy", so that somebody looks for it.

Rules:
- Pure and deterministic. It only adds a question. No line is ever filed, billed or prescribed by itself.
- A part that names work (WORK: a test, an operation, a specialist, a call, paperwork, a hospital) is asked about unless one of the known ways to say "no", "not yet",
  "done", "if ..." or "told to the patient" stands in it or governs its list. A short name that is no known word (KNOWN) is asked about too.
- A list keeps what governs it: "No MRI, CT or lumbar puncture", "Discussed risks including bleeding and more surgery", "Return in 6 months with OCT and visual field".
- An order stands for a part only if it is the same thing: paperwork about an operation is not the operation (ADMIN).
- "Send to the emergency room" is never only words, also outside the plan, unless it is a warning ("... for trouble breathing") or long over.
- tests/plan_sentences.json holds three reviewers' sentences: run old against new after any change of a word list, and read each new one by eye.
"""
import re
from functools import lru_cache
from pathlib import Path

from . import coverage as cov, drug_labels, order_details, paper_words, returns, same_again, scribe_review as sr
from .ambient import lexicon as L

I = re.I
CODE, FIELD = "plan_line", "plan[tasks]"
RESULT = order_details.RESULT                                       # the order taken() writes

# ---------- what is work for somebody ----------
HOSPITAL = order_details.HOSPITAL
CONTACT = re.compile(r"\b(?:call(?:ing)?|phone(?! (?:number|call|alarm|remind))|telephone|text (?:her|him|them|the patient|patient)|message|contact(?! lens| wear|s\b)|reach out to|speak (?:to|with)|talk (?:to|with)|discuss (?:[\w-]+ ){0,3}?with|touch base with|check with|coordinate|co-?manage\w*|e-?mail|fax|notify|inform|remind|ask|tell|let (?:\w+ ){1,4}know|page|loop in|"
                     r"be told|(?:needs?|has|have) to (?:know|hear)|send (?:\w+ ){0,4}?(?:records?|notes?|images?|photos?|scans?|results?|report)|update (?:her|his|their|the) (?:doctor|pcp|family|daughter|son|wife|husband))\b", I)
# said to the patient: "call at once for redness", "call us if ...", "call with any questions". "Call with the results" is the staff's.
SELF = re.compile(r"\b(?:call|phone|contact|message|text|ask|page|let|notify|inform|tell|speak to|talk to)(?: (?:us|me|the (?:office|clinic)|our (?:office|clinic)|back|in|right away|at once|immediately|promptly|asap|sooner|first|anytime|any time|early|same day|the same day|now))*"
                  r"\W*(?:$|\b(?:if|for|when(?:ever)?|should|sooner|earlier|and return|or return|or come|know|with (?:any|new|more|worse\w*|questions?|problems?|concerns?|changes?|symptoms?|pain|redness|flash\w*|floater\w*|vision|sudden|increas\w+)|about any)\b)", I)
_THING = (r"iv(?! contrast)|b12|folate|pressure monitor(?:ing)?|cxr|sickle|fasting (?:sugar|glucose)|ganglion cell analysis|colou?r plates|contrast sensitivity|bloods|infectious screen|work[- ]?up for|rule out (?=.*\b(?:today|now|tonight))|trough|agar|smears?|cyclo refraction|lissamine|snellen again|intravenous|ct|cta|ctv|mri|mra|mrv|pet|dexa|x-?ray|x ray|ultrasound|ultrasonogra\w+|doppler|duplex|echo(?:cardiogra\w+)?|ekg|ecg|eeg|emg|erg|eog|vep|ncs|holter|tests?|testing|titers?|titres?|serolog\w+|antibod\w+|cultures?|biops\w+|stud(?:y|ies)|"
          r"scans?|panels?|levels?|screening|screen (?:for|her|him|them|the|family|siblings)|labs?|lab ?work|blood ?(?:work|test\w*|draw|count|sugar|glucose|cultures?|pressure (?:check|now|today))|cbc|cmp|bmp|esr|crp|sed rate|ace|lysozyme|ana|anca|rpr|fta|vdrl|hla\S*|quantiferon|t-?spot|ppd|tsh|tsi|trab antibod\w+|t3|t4|a1c|"
          r"glucose|creatinine|potassium|liver (?:enzymes?|function)|lfts?|tpmt|g6pd|kidney function|lipids?|inr|platelets?|white count|urinalysis|urine|electrophoresis|vitamin \w+ levels?|spinal tap|lumbar puncture|lp|imaging|angiogra\w+|venogra\w+|autofluorescence|faf|fa|icg|photo(?:s|graph\w*)?|topograph\w+|"
          r"tomograph\w+|pentacam|pachymetry|pachy|gonioscopy|gonio|biometry|a-?scan|b-?scan|oct|octa|(?:visual )?fields?|perimetry|schirmer|specular\w*|endothelial cell count|microscopy|aberromet\w+|wavefront|refraction|prism\w*|sensorimotor|orthoptic\w*|swab|pcr|patholog\w+|cytology|specimen|genetic\w*|"
          r"genotyp\w+|allergy test\w*|measurements?|(?:lens |iol )?calculations?|polysomnogra\w+|oximetry|work-?up|pressure curve|diurnal\w*|(?:repeat|recheck|check) (?:the |her |his )?(?:eye |blood )?pressure (?:now|today|in \w+ (?:minutes|hours?))")
TEST = re.compile(rf"\b(?:{_THING})\b", I)
_BODY = re.compile(r"\b(?:ct|cta|mri|mra|pet|x-?ray|x ray|doppler|echo\w*|imaging|ultrasound|scan)\b", I)
SURGERY = re.compile(r"\b(?:\w+(?:ectom(?:y|ies)|otom(?:y|ies)|ostom(?:y|ies)|plast(?:y|ies)|pexy|rrhaph(?:y|ies)|tripsy|centesis|desis|lysis)|surger(?:y|ies)|surgical\w*|operat(?:e|ion|ing|ive)\w*|excis\w+|resect\w+|repair\w*|remov(?:e|al)|transplant\w*|graft\w*(?! (?:rejection|failure|reaction))|"
                     r"implant\w*|explant\w*|shunt|valve|stent|tube|phaco\w*|ce/?iol|ce/pciol|ppv|dsaek|dsek|dmek|pkp?|dalk|dcr|slt|alt|lpi|prp|yag|mig?s|trab|lasers?|cross-?link\w*|cxl|lasik|prk|smile|icl|evisceration|enucleation|exenteration|buckle|peel\w*|drain(?:age)?|incis\w+|i ?(?:&|and) ?[dc]|"
                     r"ipl|needling|amniotic|prokera|reposition\w*|sutur\w+|sew|stitch\w*|curett\w*|barricade|recess|punctal cautery|lipiflow|cautery|goniotomy|cord removal|silicone oil out|(?:take|pull) (?:\w+ ){0,4}?out|(?:sutures?|lens|oil) out|(?:pull|pluck) (?:the |two |three |some )?lashes|plugs? in|fillers?|botulinum|keratoprosthesis|(?:lid|entropion|ectropion|ptosis) fix|ozurdex|iluvien|yutiq|retisert|susvimo|port delivery|durysta|idose|xen|sub-?tenon\W?s?|periocular|retrobulbar|second eye|inject\w*|procedure|botox|filler|cryo\w*|debrid\w*|scrap\w+|lens exchange|irrigat\w+|probing|intubation|tarsorrhaphy|tarsal strip|levator|washout|(?:ac|vitreous) tap|tap and inject|exam(?:ination)? under anesth\w+|eua|epilat\w+|suture (?:removal|lysis)|take out|patch graft|re-?operat\w+)\b", I)
_SPECIALTY = r"retina|cornea|glaucoma|uveitis|oculoplastics?|plastics|neuro(?:-?ophth\w*)?|strabismus|pediatrics|ophthalmology"
CARE = re.compile(r"\b(?:evaluat\w+|consult\w*|refer\w*|therapist|(?:physical|occupational|vision|speech) therapy|rehab\w*|physio\w*|counsel(?:l?ing|or)|(?:second|another) opinion|specialist|clinic|services?|program|support group|social work\w*|home (?:health|nurse|care)|nurs(?:e|ing)|dietici?an|nutrition\w*|"
                  r"infusion|anesthesia|h ?(?:&|and) ?p|clearance|optometr\w+|optician|ocularist|prosthe\w+|neurolog\w+|neurosurg\w+|rheumatolog\w+|endocrin\w+|cardiolog\w+|dermatolog\w+|oncolog\w+|pulmonolog\w+|allergist|hematolog\w+|nephrolog\w+|psych\w+|ent|p[ae]?ediatrician|infectious disease|"
                  r"internist|internal medicine|primary care|pcp|(?:primary|family|regular|eye|retina|other|own) (?:care )?(?:doctor|physician)|dentist|podiatr\w+|derm|sleep medicine|(?:to|over to) (?:retina|cornea|glaucoma|neuro|uveitis|oculoplastics|plastics|peds)|(?:same day|want|if|be|never made) (?:retina|cornea)|(?:retina|cornea|derm|glaucoma|neuro\w*|oculoplastics|plastics|fellow|surgeon) (?:to|if they can)|second look|take a look|look at (?:this|the)|teacher|early intervention|hospice|wound care|social services|driving eval\w*|send (?:her|him|them) to \w+|county|university|tertiary|medical cent(?:er|re)|health department|tumou?r board|case manager|hyperbaric|pharmac\w+|dmv|employer|low vision|vision (?:services|rehab\w*)|state services|"
                  rf"(?:{_SPECIALTY})(?= (?:today|tomorrow|tonight|now|(?:this|next) (?:week|month|morning|afternoon)|on (?:mon|tues|wednes|thurs|fri)day|(?:mon|tues|wednes|thurs|fri)day|asap|urgent\w*|on call|appointment|consult\w*|eval\w*|visit|to see|clinic|specialist|service|surgeon))|(?:pediatric ophthalmology|neuro-?ophthalmology|retina|cornea|oculoplastics|uveitis)(?= for \w|\W*$)|(?:seen by|add on with|see|with) (?:the )?(?:{_SPECIALTY}))\b", I)
DESK = re.compile(r"\b(?:schedul\w+|book|arrang\w+|set (?:\w+ ){0,2}?up|order\w*|obtain|request\w*|records?|authori[sz]ation|prior auth\w*|approval|insurance|forms?|paperwork|letters?|notes? for|(?:needs|get) a note|certificat\w+|work note|disability|copy of|copies|interpreter|transport\w*|wheelchair|placard|"
                  r"(?:re-?)?fit(?:ting|ted)?(?! well| fine| good| better)|(?:fit|dispense|loan|provide|give|order) (?:[\w-]+ ){0,3}?(?:lens(?:es)?|samples?|glasses|magnifier|device|kit|coupon|plugs|shield)|samples?|trial (?:lens\w*|frame)|enroll\w*|register|sign (?:\w+ )?up|assistance program|report to|add (?:\w+ ){0,3}list|(?:add|update) (?:\w+ ){0,3}(?:allerg\w+|medication list|chart)|(?:school|work) (?:note|excuse)|excuse (?:from|for)|isolation(?: room)?|re(?:book|order|schedule|print|made|do)\b|find (?:one|her|him|a)\b|outside chart|pull (?:the |her |his |old )+(?:\w+ )?(?:chart|records?|images)|appeal|the pa|fmla|airline|medical alert|bracelet|drop aid|teach (?:her|his|the|mom|dad|him|them)\b|technician to|front desk to|billing to|pillbox|remake|refund|trial of|supply of|lens teach|into the \w+ trial|quote|abn|address|to (?:her|his|the) (?:allerg\w+|chart)|on the chart|in the chart|mark (?:her|him|as)|fall risk|exception|report the|cancellation list|(?:move|bump) (?:her|his|the|their|up)|add (?:her|him|them|on)|npo|(?:switch|change) (?:the |her |his )?pharmac\w+|(?:do|same for) the (?:left|right|other|second|fellow) eye|waitlist|waiting list|"
                  r"follow up (?:on|with)|track|chase|postoperative (?:visit|check|appointment)|look (?:up|for|into)|find out|confirm|verify|check on|vaccin\w+|immuni[sz]\w+|tetanus)\b", I)
WORK = (HOSPITAL, CONTACT, SURGERY, TEST, CARE, DESK)
# paperwork and preparation: an order that only shares the name of the operation, test or drug does not stand for it ("Cardiac clearance for cataract surgery" beside "Cataract surgery")
ADMIN = {"contact": CONTACT, **{n: re.compile(rf"\b(?:{p})", I) for n, p in {
    "clearance": r"clearance|clear\b", "insurance": r"authori|prior auth|approv|insur|coupon|assistance", "records": r"records?\b|copy of|copies|operative report|request", "before it": r"creatinine|pregnan|sedat|h ?(?:&|and) ?p\b|anesthesia|calculat", "form": r"paperwork|forms?\b|interpret|transport",
    "pharmacy": r"pharmac|infusion|samples?\b", "fitting": r"(?:re)?fit(?:ting)?\b", "hospital": r"(?:er|ed)\b(?= )|emergency|hospital|admi[ts]|ambulance|911"}.items()}}

# ---------- what is not ----------
FORMAT = re.compile(r"\b(?:drops?|gtts?|ointment|gel|tablets?|pills?|capsules?|tears|vitamins?|supplements?|omega[- ]?3|fish oil|areds\w*|steroids?|antibiotics?|antivirals?|nsaids?|\d+(?:\.\d+)? ?(?:mg|mcg|micrograms?|milligrams?|grams?|percent|%|units?|ml|cc))\b", I)
MAYBE = re.compile(r"\bconsider\w*|(?<!in )(?<!of )(?<!until )(?<!before )\bmay\b|\bmight\b|\bcould\b(?! we)|\bwould\b(?! (?:like|get|order|send|refer|call|benefit|recommend))|\blikely\b|\bpossibl[ey]\b|\bperhaps\b|\bmaybe\b|\beventual\w*|\b(?:down the (?:road|line)|later on)\b|\boptions?\b|\bversus\b|\bvs\b|\bthreshold\b|\bready to\b", I)
# a sentence that talks about something: so do all parts of its list ("Discussed risks including bleeding, infection and need for more surgery")
TALK = re.compile(r"^\W*(?:(?:we|i|again|also|and|then|long|briefly|today|extensively|have|had|a|the)\W+)*(?:discussed|discussion|discuss (?:risks|options|surgery|the)\b(?!.*\bwith (?:dr|her \w*(?:doctor|ist)\b|his \w*(?:doctor|ist)\b|\w+ology))|reviewed|review\b|explain\w*|counsel+(?:ed|ing)|went over|talked|offered|educat\w+|instruct\w*|advis\w+|told|warn\w*|reassur\w*|stress\w*|emphasi\w+|encourag\w+|importance|"
                  r"recommend(?:ed)? against|recommended|declin\w+|defer\w*|refus\w+|risks?\b|benefits|consent\w*|informed consent|(?:total )?time (?:spent|\d+)|already|questions|all questions|answered|findings|"
                  r"(?:she|he|they|patient|the patient|family|mom|dad|mother|father|parents) (?:\w+ ){0,1}?(?:understand\w*|agree\w* with|declin\w*|refus\w*|decided against|does not want|doesn't want|do not want|is aware|are aware|will think|wants to (?:wait|think)|prefers? to wait|asked))\b", I)
WANTS = re.compile(r"\b(?:wants? (?:to (?:proceed|go ahead|have|schedule|book|do)|it|the|surgery|laser)|elects?|wishes to|would like (?:to (?:proceed|go ahead|have|schedule|book|do)|the|it|surgery)|agrees? to (?:proceed|have|the|surgery|laser|start)|ready to schedule|proceed|go(?:ing)? ahead|schedul(?:e|ing)|book|order|refer|send)\b", I)
UNWANTED = re.compile(r"\b(?:declin\w+|refus\w+|hold off|holds? off|prefers|wait\b|waiting|think about|not (?:want|ready|now|interested)|defer\w*|does ?n[o']t want|against|already)\b", I)
_NO = r"no|not|never|none|without|hold off(?: on)?|defer\w*|declin\w+|refus\w+|avoid\w*|cancel\w*|don'?t|doesn'?t|won'?t|nothing|against|instead of|rather than|deny|denies|too early for|no need for|unnecessary"
NOT = re.compile(rf"\b(?:{_NO})\b", I)
NOT_FIRST = re.compile(rf"^\W*(?:(?:and|she|he|they|patient|pt|the patient|there is|is|are|has|i do|we do|do|does|did|will|should|please)\W+)*(?:{_NO})\b", I)
NOT_AFTER = re.compile(r"\b(?:not|no longer|never|isn'?t|aren'?t) (?:\w+ )?(?:needed|necessary|indicated|required|wanted|warranted|recommended|due|ready|performed|done|today|at this (?:time|point)|yet|now)\b|\b(?:unnecessary|deferred|cancell?ed|on hold|postponed|declined|refused|optional)\b", I)
PLAIN_NOT = re.compile(r"\b(?:without|no|non)[- ](?:iv |any )?(?:contrast|dye|delay|sedation|fail|later than|dilation|rush)\b|\bnot (?:before|until|later than|earlier than) (?:[\w']+ ?){1,3}|\b(?:cannot|can't|do not|don't) (?:wait|delay|miss|forget)\b", I)
DONE = re.compile(r"\b(?:done|given|performed|completed|removed|taken|placed|inserted|applied|sent|obtained|collected|drawn|injected|treated|measured|reviewed|finished|tolerated|signed|provided|dispensed|filled|received|explained|discussed|taught|shown|demonstrated|repeated|covered|scheduled already|already|was|were|today'?s|went well|had|"
                  r"excised|biopsied|cultured|epilated|drained|incised|repaired|printed|handed|scheduled (?:for|on)|ordered|booked|cleared|arranged|in place)\b|^\W*(?:\w+ ){0,2}(?!need|urged|indeed|red|bed|med)[a-z]{3,}(?:ated|rmed|osed|aced|tched|lated|ssed)\b", I)
AHEAD = re.compile(r"\b(?:will be|to be|be (?:\w+ )?(?:done|given|sent|seen)|needs?|must|should|tomorrow|next|has to|have to|get|once|until|sent? (?:(?:her|him|them|the patient|patient|pt) (?:(?:now|directly|straight|over) )?|(?:now|directly|straight|over) )to)\b", I)
RESULTS = re.compile(r"\b(?:is|was|of) \d|\b(?:is|was|came back|are|were) (?:normal|negative|positive|high|low|fine|stable|elevated|(?:five|six|seven|eight|nine|ten|eleven|twelve)\b)|\b(?:showed|shows?|reveals|confirms|grew|normal per)\b|^\W*(?:[\w-]+ ){1,3}(?:pending|stable|unchanged|normal|negative|unremarkable|reliable|clean|complete|clear|quiet|attached)\W*$", I)
AT_ONCE = re.compile(r"\b(?:now(?! that| off| on )|today|tonight|stat|at once)\b", I)
IF_POSSIBLE = re.compile(r"\b(?:if|when|as soon as|whenever) (?:at all )?(?:\w+ is available|they can (?:take|see|fit) (?:her|him|them)|possible|available|able|feasible|they can|we can|covered|approved|not (?:already )?done)\b", I)      # no condition: it is wanted
NOW = re.compile(r"\b(?:now(?! that)|today|tonight|stat|asap|urgent\w*|emergen\w+|immediate\w*|right away|at once|same day|tomorrow)\b", I)
# a condition nobody can act on today: the whole sentence waits. "Ask her cardiologist if Eliquis can be held" is a question to somebody, no condition.
WHETHER = re.compile(r"\b((?:ask|check (?:with|on)|find out|confirm|clarify|verify|see|speak (?:to|with)|discuss with) [^,;]{0,45}?)\b(?:if|whether)\b", I)
IF = re.compile(r"\b(?:if|unless|in case|in the event|assuming|provided|as long as|should (?:it|she|he|they|the|this|her|his|there|any|symptoms?|pain|vision)|sooner|earlier (?:if|for)|only (?:if|when)|when(?:ever)? (?:it|she|he|they|the|ready))\b", I)
STAFF_IF = re.compile(r"\b(?:if|unless)\b[^,;]*\b(?:(?:cannot|can'?t|can not|unable to) (?:see|take|be (?:done|seen|scheduled)|get (?:it|in|the|an?)|do|come|make|reach|wait)|(?:has|have) (?:not|never) (?:had|seen|done)|not (?:already )?(?:done|available|had)|no (?:\w+ )?(?:appointment|slot|opening)\w*)\b", I)
ONCE = re.compile(r"^\W*(?:and |then )?(?:once|when(?:ever)?|after|until|not before|before|as soon as)\b", I)
# what only another person does, or how things are: a remark, unless it also says that something is needed
FINITE = re.compile(r"(?<!\bto )\b(?:is|are|was|were|am|has|had|have(?! (?:her|him|them|the|staff|patient|someone))|does|did|can|cannot|can't|follow(?:s|ed)|following|manag(?:es|ed|ing)|checks|checked|sees|seeing|seen in|saw|goes|went|came|comes|gets|got|looks|look (?:good|great|fine|healthy|stable|better|full|clear|normal)|feels?|seems?|means?|shows?|showed|says?|said|asked|told|met|moved|lives|likes|knows|"
                    r"thinks|takes|took|drove|drives|called|brought|brings|helps|helped|works|worked|healed|healing|doing|happened|belongs?|disagree[sd]?|agree[sd]?|understands|worri(?:es|ed)|stopped|started|continues|remains?|depends|causes?|explains|answered|spent|noticed|reports|denies|states|uses|used|wears|discharged|under the care of|"
                    r"in good position|well|nicely|quiet|intact|patent|functioning|improving|resolv(?:ed|ing)|dissolves?|gave|covers|meets|fits|awaiting|waiting (?:for|on)|there(?=\W*$)|speeds?|to (?:follow|continue)(?!.*\b(?:today|now|urgent\w*)\b)|will (?:take|help|heal|resolve|go away|improve|come out|drain|clear|likely|not))\b", I)
NEEDY = re.compile(r"\b(?:needs?|should|must|has to|have to|is to|are to|to (?:be|see|get|have|go|start|clear|give|evaluate|check|call|review)|will (?:need|get|have|be (?:sent|referred|scheduled|called)|schedule|order|send|call|refer|see|arrange|request|obtain|contact|fax|ask)|due for|overdue|have (?:the |an? |her |his )?(?:[\w-]+ ){1,3}done|"
                   r"(?:is|are) (?:needed|due|required|recommended|indicated|overdue)|would (?:like|benefit)|wants? to (?:proceed|go ahead|have|schedule|book)|elects?|agrees? to (?:proceed|have)|could we|can we|can (?:you|someone|staff)|proceed|ready for surgery|going to (?:surgery|the or))\b", I)
# told to the patient, or a habit: "Take breaks from the screen", "Keep the A1c under seven"
PATIENT = re.compile(r"^\W*(?:(?:please|patient|pt|to|and|then|may|can|should|try to|okay to|ok to|fine to|mom to|also|the patient|she|he|told)\W+)*(?:take(?! (?:out|(?:\w+ ){1,4}out\b|a look|her|him|them|the patient|patient|pt|to|down|off|photos?|pictures?|cultures?|a (?:culture|biops\w+|photo\w*)|over)\b)|use|using|wear|keep|stop|finish|rest|wash|drink|eat|sleep(?! (?:study|test|lab|apnea|medicine))|turn|look(?! (?:up|for|into))|"
                     r"protect|limit|bring(?! (?:her|him|them|the) (?:back|in|\w+ in))|practice|quit|shake|continue|maintain|resume|hold|taper|increase|decrease|reduce|switch(?! (?:the |her |his )?pharmac)|change(?! (?:the |her |his )?pharmac)|apply(?! for)|instill|put(?! (?:her|him|them) (?:on|in)\b)|wait|try|enjoy|drive|driving(?! eval)|told|less|more|store|shower|lose|sees|only|scan(?= to\w*)|head(?! (?:ct|mri|and neck))|goal|target|aim|watch|observe|monitor(?! (?:the |her |his )?blood pressure while)|expect|report(?! (?:to|the|this)\b)|update(?! (?:\w+ ){0,2}(?:tetanus|allerg\w+|medication list|chart|address|phone))|get (?:enough|plenty|some|more)|follow(?! up)|"
                     r"leave|elevate|massage|patch(?! test)|discard|discontinue|add(?! (?:(?:her|him|them|the patient|patient|to|on)\b|\w+ (?:to (?:her|his|the) )?allerg))|importance|importantly|same(?! (?:day|for)\b)|no more|yearly|annual(?! supply))\b", I)
# what the patient or the family does
THEIRS = re.compile(r"^\W*(?:(?:also|and|then|please)\W+)*(?:(?:(?:she|he|they|patient|the patient|mom|dad|(?:her|his|patient's) \w+) )(?:sees|will (?:follow|ask|drive|bring|use|call|talk|think|check|continue|let|see))|check (?:the |her |his )?(?:blood )?(?:sugar|pressure) (?:daily|at home|twice)|remind\w* (?:her|him|patient|them) to (?:use|take|wear|bring|put)|"
                    r"ask (?:her|his|the|your) (?:daughter|son|husband|wife|mom|mother|dad|father|family|pharmacist))\b", I)
# the operation as a point in time or a topic, no work: "Shower after surgery", "Hold aspirin before the injection"
ANCHOR = re.compile(r"\b(?:after|before|until|since|following|prior to|about|of|post|status post|s/p)\W+(?:the |her |his |their |your |next |each |every |eye |lid |cataract |retina |the eye )*(?:surgery|laser|procedure|operation|injections?|test|scan|slt|yag|prp)\b", I)
# the clinic's own tests, done at the return visit they are named with
CLINIC = re.compile(r"\b(?:oct\w*|fields?|perimetry|photo\w*|topograph\w+|biometry|refraction|pachy\w*|gonio\w*|dilat\w*|specular\w*|a-?scan|b-?scan|fa|icg|faf|autofluorescence|angiogra\w+|prisms?|orthoptic\w*|schirmer|measurements?|consent|suture removal|remov\w+|exam|pentacam|tomograph\w+|calculations?|tests?|testing|pressures?|imaging)\b", I)
# said to one of the staff by name ("Have Maria call her with dates"), or something booked that must not take place
NAMED = re.compile(r"\W*(?:(?i:(?:latex|sulfa|\w+) allergy (?:goes )?(?:to|on|in) (?:the |her |his )?chart|(?:keep|hold) (?:her|him|the patient|them) here|(?:do not|don't) let (?:her|him|them)|bring (?:her|him|them) back (?:today|tonight|this|at|later)|come back (?:at|this|later)\b.*\btoday|dilate (?:her|him|them|the|both)\b.*\b(?:now|before)|pressure again|(?:front desk|staff|office|techs?|technician|billing|nurse|scribe) to [a-z]|(?:have|get) [a-z]+ (?:call|schedule|fax|e-?mail|send|explain|set up|book)\b|(?:could|can) (?:someone|somebody|you)\b|give (?:\S+ ){1,5}(?:now|today|here|stat)\b))|\W*(?:[Pp]lease )?(?:[Hh]ave|[Aa]sk) (?:(?:the |my |our )?(?:staff|techs?|technicians?|front desk|office|nurse|scribe)|(?!Mom|Dad|Dr|Her|His|The|Patient)[A-Z][a-z]+) (?!is\b|was\b|to help\b)[a-z]")
CANCEL = re.compile(r"\W*(?:(?:please|we will|will|also)\W+)*(?:cancel|reschedule|rebook|postpone|move(?: up)?) (?:the |her |his |their )?(?:\w+ ){0,2}(?:surger\w+|laser|procedure|appointments?|visits?|injections?|operation|biopsy|mri|ct)\b", I)
WARNING = re.compile(r"\b(?:for|with)\W+(?:(?:any|new|a|an|the|sudden|severe|worsening|increasing|signs? of|symptoms? of|sudden onset of?)\W+)*(?:trouble|difficulty|shortness|loss of|vision loss|losing|weakness|numbness|stroke(?! (?:work|eval|prot|rule))|chest pain|pain|fever|bleeding|worse\w*|flash\w*|floater\w*|curtain|headache|confusion|slurred|droop\w*|double vision|change in|decrease\w*|swelling|redness|black)\b", I)
GONE = re.compile(r"\b(?:last (?:night|week|month|year|time)|yesterday|\w+ (?:days?|weeks?|months?|years?) ago|went|seen in|sent from|came from|discharged|was (?:sent from|seen|admitted)|were|had been|has been|goes to|times a (?:week|month)|every \w+ (?:days?|weeks?)|dialysis|her infusions|his infusions|in (?:19|20)\d\d)\b", I)
SECTION = re.compile(r"\W*(?:(?:left|right|both) eyes?\W+)?(?:assessment(?! and plan)|impression|billing|exam|slit lamp exam|chief complaint|history|(?:past|family|social) (?:\w+ )?history|current (?:medications?|meds|drops)|allergies|medications|objective|subjective|findings)\b(?:\s*:|\W*$)|\W*(?:(?:my|second|first|end of|problem|slit lamp) )+(?:assessment|impression|dictation|exam|problem|one|two|three|\d)\b", I)
# what is said about the eye itself, also behind the plan ("Also note, lens OD trace NS."): the exam checks ask about findings, refraction.py about glasses numbers
EXAM = re.compile(r"\b(?:lids?|lash(?:es)?|conj\w*|sclera|cornea|ac|a/c|anterior chamber|iris|lens(?! (?:re)?fit)|vitreous|macula|fovea|disc|nerve|vessels|periphery|pupils?|motility|exam|fundus|note|vision|iop|pressures?)\b", I)
POWER = re.compile(r"(?<![\w-])[+-] ?\d|\b(?:minus|plus) (?:\d|one|two|three|four|five|six|zero)|\baxis\b|\b20/\d+|^\W*pressure\b.*\d", I)
TIME = re.compile(r"\b(?:in|within|for|every|after|over|at|on|by|q)?\s*(?:about |the next |the |a |an )?(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|twelve|couple|few|several|next|this|a|an|each|per)(?:\s*(?:-|to|or)\s*(?:\d+|\w+))?(?: of)?[ -]?(?:hours?|hrs?|days?|weeks?|wks?|months?|mos?|years?|yrs?|visits?|times?)\b", I)

# Every word that may stand in advice, reasons and small talk. A part without any word of WORK is silent only if all its words are here, in the names of the eye
# diseases (the ICD-10 list) or numbers.
KNOWN = set(re.findall(r"[a-z0-9'&+%-]+", """
a an the and or but so then also plus with without of to in on at for from by as per than that this these those it its it's is are was were be been being am do does did done have has had having will would shall should can could may might must
i i'll i'm we we'll you your she he they her him them his their our my us me who which what when where while until till before after during since because due given again still yet now today tonight tomorrow yesterday later soon first second third last next
not no nor never none neither only just very quite rather really too much more less most least many some any all both each every other another same such own few several couple one two three four five six seven eight nine ten eleven twelve once twice times time half
right left bilateral od os ou eye eyes side sides ocular visual vision sight near distance far upper lower lid lids eyelid eyelids lash lashes central peripheral superior inferior nasal temporal anterior posterior
day days week weeks month months year years hour hours minute minutes morning evening night nightly noon afternoon daily weekly monthly yearly annual annually bedtime meals season summer winter spring fall monday tuesday wednesday thursday friday saturday sunday weekend
january february march april june july august september october november december
plan plans continue continues continuing cont keep keeps keeping maintain stay stays remain use uses using start starts starting begin stop stops stopping resume restart hold increase decrease reduce taper wean add switch change changes changed changing take takes taking try trial put wear wears wearing apply
observe observes observed observing observation monitor monitoring monitored watch watching watchful waiting wait follow follows following clinically expectant conservative management manage managed treat treating treatment therapy regimen course current present otherwise as-is
return returns returning recheck re-check rechecked check checks checked come back see seen rtc f/u fu follow-up followup visit visits appointment appointments exam exams examination dilated dilate dilation undilated dfe pressure pressures iop
warm cool cold hot compress compresses soak soaks massage scrub scrubs hygiene cleanser cleaning clean baby shampoo wipes ice pack packs shield shields patch patches patching goggles sunglasses glasses spectacles spectacle bifocals progressives readers reading frames tint tinted lens lenses contact contacts scleral bandage hat uv protection
rest activity activities heavy lifting bending straining strain exercise swimming swim water shower face down positioning position sleep head bed elevated elevation upright blink blinks blinking breaks break rule humidifier fan air screen screens computer light lights lighting dark sun night driving drive drives
smoking smoke smoker tobacco diet dietary leafy greens fish vitamin vitamins supplement supplements hydration hydrate salt sugar sugars weight loss blood glucose diabetes diabetic control controlled well-controlled goal target cholesterol
precaution precautions warning warnings signs symptom symptoms flash flashes floater floaters curtain shadow redness red pain painful light sensitivity photophobia discharge tearing worse worsening worsens worsened better improves improve improved improving improvement resolved resolve resolves resolving clear clears clearing heal heals healed healing stable unchanged progress progresses progression progressing any new sudden decrease decreased loss blurry blur blurred double itching itchy swelling swollen bleeding fever headache headaches
call calls called immediately right away urgent urgently promptly asap sooner earlier early needed necessary prn needs need indicated tolerated tolerate tolerates tolerating
discuss discussed review reviewed explain explained reassure reassured reassurance counseled counselled educate educated education instructed instructions advised advice recommend recommended recommendation understand understands understood agree agrees agreed aware questions answered risks benefits alternatives consent offered patient patients pt mom mother dad father parent parents family husband wife daughter son child children caregiver
good poor fair excellent fine well great normal abnormal mild moderate severe advanced early late minimal trace small large big low high higher lower borderline active inactive quiet chronic acute recurrent new old likely unlikely probably possible possibly suspect suspected suspicion consistent related secondary primary versus vs
amsler grid home handout sheet drops drop gtt ointment gel tears artificial tear preservative preservative-free free lubrication lubricate lubricants lubricating medication medications medicine medicines meds med steroid steroids antibiotic antibiotics antihistamine antihistamines over-the-counter otc generic refill refills refilled prescription prescriptions rx
out off up down over under about around between through into onto there here if unless whether however although though instead already enough okay ok yes please let lets let's go going get getting give gives given help helps work works working make makes making want wants wanted think thinks feel feels feeling looks look looking seems like
surgery surgeon laser no-surgery cataract cataracts glaucoma retina retinal macula macular cornea corneal nerve disc optic iris pupil vitreous conjunctiva dry eyes disease wet amd armd dme cme pdr npdr erm pvd rd poag ntg ns dr bdr htn dm crvo brvo crao brao iritis uveitis chalazion stye
degrees degree clock quadrant quadrants rows row around spots spot applied disp dispense dispensed bottle bottles dose doses loading apart five insurance cover covers covered member respectively starting started finishes corner inner outer press postop post-op preop pre-op backup future step steps following pink staining dictation impression assessment billing complaint chief done
avoid avoids avoiding avoided rub rubs rubbing touch touching pool pools hot tub tubs makeup mascara allergen allergens allergy allergies allergic pets pet dust pollen gloves hands hand wash washing towel towels contagious school works days sick isolation share sharing pillow pillowcases
full full-time part-time time wearing hours while awake asleep bring brings old copy card list number numbers
nothing everything something anything else further additional intervention change necessary reason reasons cause causes caused left alone needed no-one longer lasts below above finish finished end ended flying travel altitude nose blow blowing decongestants outdoor outdoors tight signs finding findings visually significant sorry actually scratch hmm oops whoops pardon nope correction typo mistake edit strike fix that's reverse age ages years-old tylenol acetaminophen ibuprofen advil soreness extend extended
benign lesion cosmetic polycarbonate protective eyewear sports mediterranean closely diary migraine result results op slow happy supportive care moisture sunscreen rust ring made numbness observation elects siblings examined okay thank you thanks everyone
d c bp bs sx tx pred obs cpm wk wks mo mos yr yrs hyg ed pleased safety mowing rubbing cleaning solution twenty halos fade fades dysphotopsia usually fly light duty color hair flare centered polarized glare amblyopia nearly gone restriction cut back coffee vegetables merry christmas eliquis episode track heat everything centered stronger skin tag patient's
""".lower()))
_FILL = set("a an the and or of to in on at for from by with as per is are be it this that then also please her his their our my your she he they we i will plan plus both right left od os ou eye eyes side now today tonight tomorrow stat asap urgent urgently soon next first week month year day visit within about "
            "send sent get obtain order schedule arrange book set up need needs do have check repeat test tests testing study evaluation new again before after if not room department".split())


@lru_cache(1)
def _diseases() -> frozenset:
    """The words of the ICD-10 names of eye diseases: "Epiretinal membrane both eyes" in a plan is a reason, not work."""
    path = Path(__file__).parent / "coding_data" / "icd10cm-2026-eye.tsv"
    return frozenset(w for w in re.findall(r"[a-z]{4,}", path.read_text(encoding="utf-8").lower()))


# ---------- does an order, a code or another question stand for this part? ----------
def _stem(w: str) -> str:
    w = {"er": "emergency", "ed": "emergency", "hospital": "emergency", "labs": "blood", "admission": "admit", "iv": "intravenous", "bp": "pressure", "immediate": "now", "fitting": "fit"}.get(w, w)
    return w[:6]


# two names of one thing: a draft may call the cross-linking CXL
_SAME = [(re.compile(rf"\b(?:{p})\b", I), f" {w} ") for w, p in {
    "crosslink": r"(?:corneal )?(?:collagen )?cross-?link\w*|cxl", "dcrsurgery": r"dacryocystorhinostomy|dcr", "lumbar": r"lumbar puncture|spinal tap|lp", "sltlaser": r"selective laser trabeculoplasty|slt", "physical": r"physical therapy|pt(?= (?:referral|eval\w*))",
    "pcp": r"(?:primary|family|regular) (?:care )?(?:doctor|physician|provider)|primary care|pcp", "xray": r"x-?ray|x ray|radiograph", "echocard": r"echo(?: of the heart)?|echocardiogra\w+", "genetic": r"genetic\w*|gene", "eyemuscle": r"strabismus|eye muscle",
    "liftptosis": r"ptosis repair|levator (?:advancement|repair|resection)", "xcatop": r"ce/?iol|cataract (?:surgery|extraction)|phaco\w*", "blood": r"blood (?:work|tests?)|labs?(?: work)?"}.items()]


def _key(text: str) -> set[str]:
    text = TIME.sub(" ", text.lower())
    for rx, w in _SAME:
        text = rx.sub(w, text)
    return {_stem(w) for w in re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", text) if w not in _FILL and (len(w) > 1)}


_SERVICES = next(words for what, _, words, _ in order_details.GROUPS if what == "specialist")
_BLOOD = re.compile(r"\b(?:blood|cbc|cmp|bmp|esr|crp|sed rate|ace|ana|anca|rpr|fta|vdrl|hla\S*|quantiferon|t-?spot|tsh|tsi|t3|t4|a1c|glucose|creatinine|potassium|platelets?|lysozyme|lipids?|inr|liver|lfts?|titers?|antibod\w+|serolog\w+|white count|levels?|labs?|serum)\b", I)


@lru_cache(2048)
def _names(text: str) -> frozenset:
    """The tests, operations and services a text names, whatever the wording ("phaco" and "cataract surgery" are one)."""
    return frozenset({(what, n) for what, ctx, words, _ in order_details.GROUPS if what != "drug" and (not ctx or ctx.search(text)) for n in order_details._names(words, text)} |
                     {("order", n) for n, rx in cov.ORDER_RX if rx.search(text)} | {("procedure", n) for n, rx in L.PROC_RE if rx.search(text)})


@lru_cache(2048)
def _admin(text: str) -> frozenset:
    return frozenset(n for n, rx in ADMIN.items() if rx.search(text))


def _holds(entry: str, part: str) -> bool:
    """Does this order, code or line of the question stand for this part of the plan?"""
    if _admin(part) - _admin(entry):                                # "Cardiac clearance for cataract surgery" beside "Cataract surgery right eye"
        return False
    if SURGERY.search(part) and TEST.search(entry) and not SURGERY.search(entry):      # "Ptosis repair" beside "Ptosis visual field"
        return False
    a, b = _names(part), _names(entry) | {("specialist", n) for n in order_details._names(_SERVICES, f"refer to {entry}")}
    want, have = _key(part), _key(entry)
    if a and a <= b or want and want <= have:
        return True
    if want == {"surger"} and not AT_ONCE.search(part) and SURGERY.search(entry) and sr.sides(part) <= sr.sides(entry):      # "Schedule surgery for the left eye" beside "Cataract surgery left eye"
        return True
    return (len(want & have) * 2 >= len(want) if want else " ".join(part.lower().split()) in entry.lower()) and not a - b


# ---------- a sentence and its parts ----------
# where one instruction ends and the next begins: commas, semicolons, "then", and "and" before a verb or between two tests
_VERB = (r"(?:start|stop|continue|begin|order|schedule|refer|send|get|obtain|call|message|return|follow|recheck|see|check|repeat|arrange|book|admit|transfer|take|use|patch|keep|avoid|observe|monitor|discuss\w*|consider|wear|ask|contact|notify|come|give|"
         r"add|increase|decrease|taper|set|have|let|fax|request|proceed|do|tell|switch)")
_SPLIT = re.compile(rf"\s*(?:[,;](?!\s*(?:dr\b|for\b|with\b|because\b|since\b|until\b|by\b|(?:urgent\w*|emergently|sooner|earlier|immediately) (?:if|when)\b))|(?<!\bdr)(?<!\bmr)(?<!\bms)(?<!\d)\.(?=\s|$)|(?<!before )(?<!by )(?<!until )(?<!since )\bthen\b|\b(?:and|but|also)\b(?= {_VERB}\b))\s*", I)
_AND = re.compile(r"\s*(?:\band\b|\bplus\b|\+|&)\s*", I)
LABEL = re.compile(r"\W*(?:labs?|tests?|blood ?work|imaging|orders?|referrals?|meds?|medications?|surgery|follow-?up)\s*:", I)
# what only says which eye, when or how belongs to the part before it: "Pars plana vitrectomy, left eye, next month"
_TAIL = re.compile(r"\W*(?:(?:the|in|on|at|within|by|and|for|this|next|first|both|right|left|upper|lower|od|os|ou|eyes?|lids?|side|sides|please|now|today|tonight|stat|asap|urgent(?:ly)?|routine|soon|tomorrow|later|days?|weeks?|wks?|months?|mos?|mornings?|afternoon|\d+|one|two|three|four|six|"
                   r"(?:mon|tues|wednes|thurs|fri)day|(?:with|without|no|non) (?:iv )?contrast|not before (?:\w+ ?){1,3})\b\W*)+", I)
# an instruction to the staff, by its first word
STAFF = re.compile(r"\W*(?:(?:we|i|i'?ll|we'?ll|will|would|please|also|and|then|so|to|staff|office|front desk|have (?:the )?(?:staff|office|front desk|technician)|let'?s|need to|she|he|they|needs? to|should|must|can (?:we|you)|could (?:we|you))\W+)*(?:recommend|refer|send|order|schedule|obtain|get|call|arrange|book|request|fax|contact(?! lens)|"
                   r"notify|inform|message|admit|transfer|set up|ask|page|phone|discuss with|talk to|speak (?:to|with)|repeat|find out|confirm|verify|coordinate|proceed|go(?= (?:to|ahead)\b)|(?:biopsy|culture)(?= (?:the|her|his|left|right|if|today|now|and|od|os)\b)|draw|submit|file|dispense|enroll|remind|give|fit|clear)\b", I)
HEAD = re.compile(r"\W*(?:(?:and|so|my|the|our) )*(?:(?:assessment (?:and|&) )?plan|a/?p|recommendations?|next steps?|p(?=\s*:))\b\s*(?:is(?: to)?\b|[:,.])?\s*", I)
_START = re.compile(r"\W*(?:(?:and|so|my|the|our) )*(?:(?:assessment (?:and|&) )?plan|a/?p|recommendations?|next steps?|p(?=\s*:))\b\s*(?:is\b|[:,.])", I)


def _strip_head(s: str) -> str:
    m = HEAD.match(s)                                               # only at the start: "Handicap placard" keeps its letters
    return s[m.end():].strip() if m else s.strip()


def _sentences(text: str) -> list[str]:
    text = re.sub(r"\b(Dr|Mr|Mrs|Ms)\.", r"\1", text)
    return [_strip_head(" ".join(text[a:b].split())) for a, b in sr.sentences(text)]


def _parts(s: str) -> list[tuple[int, int, str]]:
    """(start, end, what stands before it) of each part of a sentence."""
    raw, at, sep = [], 0, ""
    for m in _SPLIT.finditer(s):
        raw.append((at, m.start(), sep))
        at, sep = m.end(), m[0].strip().lower()
    raw.append((at, len(s), sep))
    out: list[tuple[int, int, str]] = []
    for a, b, sep in raw:
        if m := LABEL.match(s, a, b):
            a = m.end()
        pieces, x = [], a
        for m in _AND.finditer(s, a, b):
            pieces.append((x, m.start()))
            x = m.end()
        pieces.append((x, b))
        words = s[a:b]
        two = len(pieces) > 1 and (NEEDY.search(words) or not (FINITE.search(words) or RESULTS.search(words))) and all(TEST.search(s[x:y]) or SURGERY.search(s[x:y]) or CARE.search(s[x:y]) for x, y in pieces) \
            and not re.search(r"\b(?:refer\w*|consult\w*|send|fax|request|call|clearance)\b.*\b(?:for|and)\b", words, I)      # "Refer to oculoplastics for ptosis repair and blepharoplasty" is one errand
        for k, (x, y) in enumerate(pieces if two else [(a, b)]):
            while x < y and s[x] in " .:-":
                x += 1
            while y > x and s[y - 1] in " .:-":
                y -= 1
            if x == y:
                continue
            if out and sep in (",", ";", "") and k == 0 and _TAIL.fullmatch(s[x:y]):
                out[-1] = (out[-1][0], y, out[-1][2])
            else:
                out.append((x, y, sep if k == 0 else "and"))
    return out


@lru_cache(64)
def spoken_plan(text: str) -> tuple[str, ...]:
    """The physician's sentences behind the spoken heading, and those before it that send the patient to a hospital. Without any heading: what is ordered behind the assessment."""
    spans = [" ".join(text[a:b].split()) for a, b in sr.sentences(text)]
    at = next((k for k, s in enumerate(spans) if _START.match(s)), len(spans))
    seen = next((k for k, s in enumerate(spans[:at]) if re.match(r"\W*(?:assessment|impression|diagnos[ie]s)\b", s, I)), at)
    early = [s for k, s in enumerate(spans[:at]) if (order_details.SENDS.search(s) or k > seen and HOSPITAL.search(s)) and not GONE.search(s) and not IF.search(s) and (not re.search(r"\b(?:told|advised|said|came|sent her|sent him)\b", s, I) or k > seen) or k > seen and at == len(spans) and (STAFF.match(s) or (NEEDY.search(s) or NOW.search(s) or re.match(r"\W*i (?:want|need|would like)\b", s, I)) and _work(s))]
    return tuple(_strip_head(s) for s in (*early, *spans[at:]))


@lru_cache(256)
def _letters(text: str) -> tuple:
    from . import letters      # reads the database elsewhere, so not at the top
    return tuple(a["said"].lower() for a in letters.asked(text) or () if not a["off"])


_LETTER = re.compile(r"\b(?:letters?|ltr|notes?|message|copy|let|know|update|cc|fax|send|write|report|notify|inform|tell|share|informed|email|e-mail)\b", I)


def _letter(part: str, sentence: str) -> bool:
    return bool(_LETTER.search(part)) and (bool(_letters(part)) or any(part.lower() in said for said in _letters(sentence)))


def _known(part: str) -> bool:
    words = re.findall(r"[a-z][a-z'-]*", part.lower())
    return all(w in KNOWN or w.rstrip("s") in KNOWN or w in _diseases() or all(x in KNOWN or x in _diseases() for x in w.split("-")) for w in words)


# words of drug names that are ordinary words ("Contact lens fitting", "Serum ACE", "Cardiology to clear her")
_NO_DRUG = frozenset("lubricating sodium optic contact lens lenses clear patch patches shield bandage implant serum plugs dilation injection triple white green mineral hygiene pressure surgery tears light heavy cleanser solution saline baby water balance relief vision ocular gentle advanced extra care".split())


@lru_cache(1)
def _drug_names() -> frozenset:
    rows = [" ".join(line.split("|")[:2]) for line in f"{drug_labels.DRUGS}\n{drug_labels.COMBINED}".splitlines()]
    return frozenset(re.findall(r"[a-z]{5,}", " ".join([*rows, drug_labels.OTHER, drug_labels.NOT_COMPARED]).lower())) - _NO_DRUG


def _drug(part: str) -> bool:
    return bool(L.ANY_MED.search(part) or FORMAT.search(part) or sr.FREQ.search(part) or set(re.findall(r"[a-z]{5,}", part.lower())) & _drug_names())


def _work(bare: str):
    """The word that makes this part work for somebody. "Shower after surgery": the surgery is only a point in time."""
    bare = ANCHOR.sub(lambda m: " " * len(m[0]), bare)
    return next((m for rx in WORK if (m := rx.search(bare)) and not (rx is CONTACT and SELF.match(bare, m.start()))), None)


CORRECTED = re.compile(r"\b(?:i mean|no,? wait|wait|sorry|scratch that|correction|make that|strike that)\b", I)


# a note for work or school, or a prior authorization, in words that paper_words.py does not understand: "Work letter stating she cannot drive", "Prior auth for injections"
PAPER = re.compile(r"\b(?:(?:work|school|gym|camp|employer|job|sports?|football|soccer|basketball|baseball|swim(?:ming)?|day ?care|college|university|practice|team|return[ -]to[ -](?:work|school|gym)|off[ -]work|out[ -]of[ -]work|sick|doctor'?s?|restrictions?|status) (?:\w+ )?(?:note|letter|excuse|slip)|(?:note|letter|excuse|slip) (?:for|to|from) (?:the |her |his |their )?"
                   r"(?:work|school|gym|camp|employer|job|boss|teacher|class|professor|principal|college|university|coach|team|practice)|excuse (?:her|him|them|the patient|pt)\b|(?:write|give|make) (?:her|him|them) (?:a|an) (?:note|excuse|slip)|"
                   r"(?:write|give|make|do|needs?|requires?|wants?|requests?) (?:(?:her|him|them|up) )?(?:a|an|the) (?:short |quick )?(?:note|letter|excuse|slip) (?:that|saying|stating|so)|(?:note|letter|slip) (?:saying|stating)|(?:prior|pre)[ -]?auth\w*)\b", I)
PAPER_OVER = re.compile(r"\b(?:no|not|never|already|last|previous|declin\w*|refus\w*|cancel\w*|skip|show me|pending|approved|granted|denied)\b(?=.*\b(?:note|letter|excuse|slip|\w*auth\w*)\b)|"
                        r"\b(?:note|letter|excuse|slip|\w*auth\w*)\b(?:(?!\b(?:stating|saying|that)\b).)*\b(?:not (?:needed|required|necessary)|unnecessary|declin\w*|refus\w*|pending|approved|granted|denied|in place|on file|given|provided|printed|done|completed?|reviewed|received|handed|sent|faxed|"
                        r"mailed|signed|written|says|said|states|expired?s?|valid|active)\b|\?\s*$", I)


def _paper(p: str, s: str) -> bool:
    if re.match(r"\W*(?:please )?(?:can|could|would) you\b", s, I):      # "Can you do a letter for work?" asks for it
        p, s = p.rstrip(" ?"), s.rstrip(" ?")
    return bool(PAPER.search(p)) and bool(PAPER.search(rest := paper_words.left(p.strip(" .,;"), s))) and not PAPER_OVER.search(rest)


def _is_work(p: str, s: str) -> bool:
    """Is this part of the sentence something somebody has to do? When unsure: yes. What makes it a "no" are whole known ways to say it."""
    if NAMED.match(p) or CANCEL.match(p) or _paper(p, s):
        return True
    bare = PLAIN_NOT.sub(" ", IF_POSSIBLE.sub(" ", re.sub(r"\bon[- ]call\b", " ", p, flags=I)))
    if m := WHETHER.search(bare):                                   # "Ask her cardiologist if Eliquis can be held"
        if not re.match(r"see|check on", m[1], I) or DESK.search(bare[m.end():]) or CARE.search(bare[m.end():]):
            return not SELF.match(bare, m.start()) and not NOT_FIRST.match(bare)
        return False
    send = HOSPITAL.search(bare)
    if send and STAFF.match(bare) and re.search(r"\bunless\b", bare, I):      # "Send to the ER unless retina can see her within the hour"
        return True
    if send and not re.match(r"\W*\w+ (?:records?|notes?|reports?|summary)\b", bare[send.start():], I):
        warning = WARNING.search(bare, send.end() - 1) and not AT_ONCE.search(bare) and not re.search(r"\b(?:sen[dt]|transfer|admit)\b", bare, I)
        return not (warning or GONE.search(bare) or NOT_FIRST.match(bare) or IF.search(bare) and not (AT_ONCE.search(bare[:IF.search(bare).start()]) or STAFF_IF.search(bare)))
    if cond := IF.search(bare):                                     # "Inject if fluid returns": not yet. "Do it at the hospital if she cannot come": somebody has to know
        if STAFF_IF.search(bare):
            return bool(_work(bare))
        bare = bare[:cond.start()]
        if not AT_ONCE.search(bare):
            return False
    work, staff = _work(bare), STAFF.match(bare)
    if NOT_FIRST.match(bare) or NOT_AFTER.search(bare) or work and NOT.search(bare[:work.start()]):
        return False
    me = SELF.search(bare)
    if me and me.start() < 40 and not (work and work.re is not DESK and work.start() < me.start()) or re.search(r"\byour\b", bare, I):
        return False
    if THEIRS.match(bare):
        return False
    if work and re.match(r"\W*(?:i |we )?recommend(?:ed)? (?!against)", bare, I) and work.re is not DESK and not UNWANTED.search(s):
        return True
    if TALK.match(bare):
        return bool(work and work.re in (SURGERY, TEST) and WANTS.search(s) and not UNWANTED.search(s))      # "Discussed SLT, she wants to go ahead"
    if PATIENT.match(bare) and not (work and (work.re is CONTACT or AT_ONCE.search(bare) and work.re in (TEST, SURGERY))):
        return False
    needy = NEEDY.search(bare)
    told = re.sub(r"\b(?:since|because|as|before|until|when|while) (?:she|he|they|it|the|her|his|i)\b.*", "", bare, flags=I)      # "Sickle prep today since he has a hyphema": no remark
    if not staff and not needy and (FINITE.search(told) or RESULTS.search(told)) or RESULTS.search(told) and not staff:
        return False
    if work and DONE.search(bare) and not staff and not AHEAD.search(bare):
        return False
    if work and work.re in (SURGERY, TEST) and staff is None and (m := re.search(r"\bwith possible\b", bare, I)) and work.end() <= m.start():
        return True                                                 # "Exam under anesthesia left eye with possible enucleation"
    if (m := MAYBE.search(bare)) and not NOW.search(bare) and not (staff and m.start() > 12 and re.search(r"\bpossible|\bif\b", m[0], I)):
        return bool(re.search(r"\bfor possible\b", bare, I) and work and CARE.search(bare[:m.start()] or bare))
    if cov.RETURN.search(bare) and not (work and (work.re is CONTACT or work.re is TEST and _BLOOD.search(bare) or work.re is TEST and re.search(rf"{_BODY.pattern}|\b(?:fa|icg|\w*angiogra\\w+)\\b", bare, I) or work.re is DESK and _OFFICE.search(bare))) and not (work and work.re is CARE and not staff and re.search(r"today|tomorrow|this|with", bare, I)):
        return False
    if returns.named_visits(bare) or returns.next_day_return(bare, cov.dt.date(2000, 1, 1)) and not re.search(r"\bcurve\b", bare, I) or _letter(p, s) or paper_words.covers(p, s):
        return False
    if work and work.re is CARE and _drug(bare) and re.search(r"\bfrom (?:her|his)\b", bare, I):      # "Aspirin 81 mg from her cardiologist"
        return False
    if _drug(bare) and not (work and (work.re in (CONTACT, TEST, CARE, DESK) or re.match(r"ozurdex|iluvien|yutiq|retisert|susvimo|port|durysta|idose|xen|sub|periocular|retrobulbar|botulinum|filler|\w+ tap", work[0], I))):      # the drug checks ask about drugs
        return False
    if POWER.search(bare) and not (work and work.re not in (TEST, SURGERY)) and not re.search(r"\b(?:order|send|call|fit|dispense)\b", bare, I):
        return False
    if work:
        return True
    # nothing in it is work we know of: asked about if it is a short name of something we do not know ("Handicap tag"), no sentence about something
    words = re.findall(r"[a-z][a-z'-]*", bare.lower())
    # ... and it is the whole sentence: "Wound leak, suture it": the first part is the reason
    return bool(staff and not _known(bare)) or len(_parts(s)) == 1 and not re.search(r"\b(?:suspected|suspect|ago|dense|usually|again|even)\b", bare, I) and 1 <= len(words) <= 4 and any(len(w) > 3 for w in words) and not (_known(bare) or EXAM.search(bare) or DONE.search(bare) or NOT.search(bare) or re.match(r"\w+(?:ing|ly)\b", words[0]))


def _list_end(parts: list, s: str, k: int) -> int:
    """The last part of the list that part k begins: "No MRI, CT or lumbar puncture", "Discussed risks including bleeding, infection and more surgery"."""
    for j in range(k + 1, min(k + 9, len(parts))):
        a, b, sep = parts[j]
        p = s[a:b]
        if STAFF.match(p) or AT_ONCE.search(p) or NEEDY.search(re.sub(r"\bneeds? for\b", " ", p)) and _work(p) or len(p) > 60:
            return k
        if sep in ("and", "or", "but") or re.search(r"\b(?:and|or|nor)\b", p, I):
            return j if sep != "but" else j - 1
    return k


@lru_cache(512)
def _wanted(s: str) -> tuple[tuple[int, int], ...]:
    """The parts of one sentence of the plan that somebody has to do, whatever stands on the lists already."""
    if cov.QUESTION.search(s) or SECTION.match(s):
        return ()
    if (m := CORRECTED.search(s)) and m.start() > 5:                # "Schedule the left eye, I mean the right eye": one line with all its words
        first = next((a for a, b, _ in _parts(s) if a < m.start() and _is_work(s[a:b], s)), None)
        return ((first, len(s.rstrip(" .;"))),) if first is not None else ()
    parts, out, k = _parts(s), [], 0
    while k < len(parts):
        a, b, _ = parts[k]
        p, last = s[a:b], k == len(parts) - 1
        if not last and (m := re.match(r"\W*(?:but |and |or )?(?:only )?(?:if|unless|in case|assuming|provided|should)\b", s[parts[k + 1][0]:], I)) and k + 1 == len(parts) - 1:
            x, y, _ = parts[k + 1]                                  # "Trabeculectomy left eye, if the drops fail"
            if _paper(p, s) or STAFF_IF.search(s[x:y]) and _is_work(p, s):
                out.append((a, y))
            elif IF_POSSIBLE.search(s[x:y]) or AT_ONCE.search(p):
                out += [(a, b)] if _is_work(p, s) else []
            k += 2
            continue
        if re.match(r"\W*(?:if|unless|in case|in the event|assuming|provided|should (?:she|he|they|it|the|there|any))\b", p, I) and not last:
            whole = STAFF_IF.search(p) and any(_work(s[x:y]) for x, y, _ in parts[k + 1:]) or any(_paper(s[x:y], s) for x, y, _ in parts[k + 1:])      # "If imaging cannot be done today, send her to the ER"
            j = k + 1
            while j + 1 < len(parts) and parts[j + 1][2] not in (",", ";", "") and not re.match(r"\W*(?:meanwhile|in the meantime|for now|today)\b", s[parts[j + 1][0]:], I):                  # "..., switch to tobramycin and call her"
                j += 1
            out += [(a, parts[j][1])] if whole else []
            k = j + 1
            continue
        if ONCE.match(p) and not last and not _work(p[:0] + p.split(",")[0]) or ONCE.match(p) and not last and not STAFF.match(p):
            x, y, _ = parts[k + 1]                                  # "Once the infection clears, dacryocystorhinostomy left side": with its condition, or it would say "do it"
            if (w := _work(s[x:y])) and w.re in (TEST, SURGERY, CARE) and _is_work(s[x:y], s):
                out.append((a, y))
            k += 2
            continue
        if NOT_FIRST.match(p) or TALK.match(p) or PATIENT.match(p) or HOSPITAL.search(p) and not _is_work(p, s):
            j = _list_end(parts, s, k)
            if j > k:
                k = j + 1
                continue
        if _is_work(p, s):
            out.append((a, b))
        elif cov.RETURN.search(p) and not CONTACT.search(p):
            while k + 1 < len(parts):                               # "Return in 6 months with OCT and visual field": done at that visit
                x, y, sep = parts[k + 1]
                q = s[x:y]
                if re.match(r"(?:again )?in (?:\w+ ){1,3}(?:days?|weeks?|months?|years?)\b", q, I) or CLINIC.search(q) and not (_BODY.search(q) and not re.search(r"\boct|imaging", q, I) or AT_ONCE.search(q) or HOSPITAL.search(q) or CONTACT.search(q) or CARE.search(q)
                                                                                                                                or re.match(rf"\W*(?:order|schedule|refer|send|obtain|call|book)\b", q, I)):
                    k += 1
                else:
                    break
        k += 1
    return tuple(out)


def _asked(items) -> tuple[str, ...]:
    """What the other questions are about, by their FIELD: a question about the referral of a sentence says nothing about the scan in it."""
    out = []
    for _, field, message in items:
        name = (re.match(r"\w+\[(.+)\]$", field or "") or [None, ""])[1]
        quote = " ".join(re.findall(r'"([^"]+)"', message))
        if field in (FIELD, None) or not name:
            continue
        pieces = [q[a:b] for q in [_strip_head(quote)] for a, b, _ in _parts(q)]
        if name == "referral":
            out += [p for p in pieces if cov.REFERRAL.search(p) or re.search(r"\brefer|\bconsult", p, I)] or [quote]
        elif name == "blood tests":
            out += [p for p in pieces if _BLOOD.search(p)] or [name]
        elif name == "treatment" or field.startswith("orders[") and not any(n == name for n, _ in cov.ORDER_RX):
            out.append(name if name != "treatment" else quote)
        else:
            rx = next((r for n, r in [*cov.ORDER_RX, *L.PROC_RE] if n == name), None)
            out += [p for p in pieces if rx and rx.search(p)] or [name]
    return tuple(out)


def _stands(p: str, entries: tuple, asked: tuple, resulted: tuple) -> bool:
    """Is this part on the list of orders, among the codes, or asked about by another question already?"""
    if resulted and re.match(r"\W*(?:\w+ )?(?:swab|cultur|biops)", p, I) and re.search(r"\b(?:swabbed|cultured|biopsied|plated|sent|taken)\b", p, I) and not CONTACT.search(p):
        return True                                                  # the taking itself, told in words the order does not repeat
    if resulted and re.search(r"\b(?:result|patholog\w+|lab)\b", p, I) and not CONTACT.search(p) and any(re.search(r"patholog|biops", p, I) and "biops" in r or not re.search(r"patholog|biops", p, I) for r in resulted):
        return True                                                  # "Sent to pathology" beside "Result of the biopsy"
    whom = re.split(r"\b(?:for|regarding|about|to (?:discuss|evaluate|rule))\b", p, maxsplit=1)[0] if cov.REFERRAL.search(p) or re.match(r"\W*(?:please )?(?:refer|consult)", p, I) else ""
    to = order_details._names(_SERVICES, whom)
    if to and any(to <= order_details._names(_SERVICES, e) for e in entries):                  # "Refer to oculoplastics for biopsy": the referral is on the list
        return True
    plain = " ".join(p.lower().split())
    return any(_holds(e, p) or plain in " ".join(e.lower().split()) for e in (*entries, *asked))


_SENT_ON = re.compile(r"\W*(?:(?:please|then|we will|i will|we'll|i'll) )*(?:transfer|send|admit|refer|call|fax|page|e-?mail|drive|fly)\b", I)
# "Corneal scraping and culture taken today": one act, its result is on the list
_SCRAPED = re.compile(r"\W*(?:the )?(?:(?:corneal|conjunctival) )?(?:scrap(?:es?|ings?)|smears?|gram stain)\W*", I)


# "Tell the front desk to call her daughter", said in the middle of the exam: it stands in no plan, so nobody would be told
TOLD = re.compile(r"\W*(?:please )?(?:(?:tell|ask|have|remind|let) (?:the )?(?:front desk|front office|reception(?:ist)?|staff|office|technicians?|techs?|nurse|scheduler|billers?) (?:(?:not )?to (?!(?:turn|dim|close|open|wait|hold|step|hurry|stop)\b)|know |that |get |call |book |schedule |send |obtain |order |fax )|(?:tell|remind|advise|instruct) (?:her|him|them|the patient|patient|pt) (?:not to (?!(?:blink|look|move|squeeze|close|open|talk|breathe|worry)\b)|to (?=(?:use|wear|take(?! (?:her|his|their|off))|bring|call|come(?= (?:back|in|right|to|if|immediately|when))|avoid|apply|rinse|wash|clean|get|see|check|make|rub|sleep|schedule|book|finish|buy|order|pick|watch for)\b)))\S", I)


def lines(text: str, draft_plan: str | None, plan: str | None, orders, billing, items=()) -> list[str]:
    """The parts of the plan that are nobody's, word for word. text: the physician's words; plan: the submitted one; items: what the other checks ask about."""
    if not (plan or text):
        return []
    entries = tuple(dict.fromkeys([o.title for o in orders] + [c.description for c in (*billing.procedures, *billing.diagnostics)]))
    resulted = tuple(o.title.lower() for o in orders if re.search(r"\bresults?\b", o.title, I))
    asked, no_drug = _asked(items), _asked([i for i in items if not (i[1] or "").startswith("medications[")])
    mine = _sentences(plan or "")
    had = _key(draft_plan or "")
    said = [s for s in spoken_plan(text) if (k := _key(s)) and len(k & had) * 2 < len(k) and s not in mine]      # what the draft's plan lost; what the physician took out of the plan is out
    out: list[str] = []
    for s in dict.fromkeys(mine + said):
        before = None                                               # the last part taken: (start, end)
        for a, b in _wanted(s):
            p = s[a:b]
            # "Transfer to Johns Hopkins": a name taken for a drug never answers for somebody who has to be told
            if _stands(p, entries, no_drug if _SENT_ON.match(p) else asked, resulted) or same_again.is_all(p) or resulted and _SCRAPED.fullmatch(p) and _TAKEN.search(t := re.split(r"[,;]", s[a:])[0]) and not _NOT_TAKEN.search(t):
                before = None
            elif before and s[before[1]:a].strip(" ,&").lower() in ("", "and", "plus") and not re.match(rf"\W*{_VERB}\b", p, I) and b - before[0] <= 160 and _kind(p)[0] == _kind(out[-1])[0] != "referral" and not sr.sides(s[before[0]:before[1]]):
                before = (before[0], b)                             # "ESR, CRP and platelets stat" is one line
                out[-1] = s[before[0]:b]
            else:
                out.append(p)
                before = (a, b)
    held = _key(plan or "")
    for s in (" ".join(text[a:b].split()).rstrip(" .;") for a, b in sr.sentences(text)):
        if TOLD.match(s) and len(_key(s) & held) * 2 < len(_key(s)) and s not in out and not _stands(s, entries, asked, resulted):
            out.append(s)
    return [x for x in dict.fromkeys(x.replace('"', "'") for x in out)]


def questions(text: str, draft_plan: str | None, plan: str | None, orders, billing, items=()) -> list[sr.Item]:
    found = lines(text, draft_plan, plan, orders, billing, items)
    return [("uncertain", FIELD, "Plan: nobody is told about " + " and ".join(f'"{x}"' for x in found))] if found else []


_OFFICE = re.compile(r"\b(?:records?|authori[sz]ation|prior auth\w*|approval|insurance|clearance|forms?|paperwork|transfer\w*|copy of|report from|operative report|interpreter|transport\w*|wheelchair|isolation room|assistance program)\b", I)


def _kind(words: str) -> tuple[str, str]:
    """(kind of order, who does it): signing gives referrals to the front desk and everything else to the technician."""
    if HOSPITAL.search(words) or CONTACT.search(words) or _OFFICE.search(words) and not re.match(r"\W*(?:\w+ )?photo", words, I) or re.match(r"\W*(?:please |we will |i will )*(?:refer|consult)", words, I):
        return "referral", "front desk"
    if CARE.search(words) and not re.match(r"\W*(?:please )?(?:schedule|book) (?:the )?\w*(?:surgery|laser|ectomy)", words, I):      # somebody else's clinic
        return "referral", "front desk"
    if SURGERY.search(ANCHOR.sub(" ", words)) and not re.search(r"\bbiops\w+|\bpatholog", words, I):
        return "procedure", "technician"
    if TEST.search(words):
        return ("imaging" if _BODY.search(words) else "test"), "technician"
    return "referral", "front desk"


def tasks(message: str) -> list[dict]:
    """The lines of a question, as the order one press would add."""
    out = []
    for w in re.findall(r'"([^"]+)"', message):
        kind, who = _kind(w)
        eyes = () if CORRECTED.search(w) else sr.sides(w)          # which eye it is then: asked about once it is an order
        out.append({"words": w[:1].upper() + w[1:], "kind": kind, "who": who, "eye": "OU" if len(eyes) == 2 else next(iter(eyes), "NA")})
    return out


def no_eye(title: str) -> bool:
    """Paperwork, a call, a hospital: no eye belongs to it, whatever the rest of its sentence was about."""
    return bool(errand(title) and not (SURGERY.search(title) or TEST.search(title)) or _OFFICE.search(title) or HOSPITAL.search(title) or re.match(r"\W*(?:sign )?(?:consent|\w+ anesthesia|specimen)", title, I))


def errand(title: str) -> bool:
    """Is this "referral" a call, records to fetch or a visit here to book? Then no report comes back: signing makes it a plain task of the front desk. Anything that may be a visit with another doctor is none."""
    if re.search(r"\brefer|\bletter|\bconsult|\bevaluat|\btherap|\brehab|\bopinion\b|\bclinic\b", title, I) or order_details.SENDS.search(title) or re.match(r"\W*(?:to )?(?:the )?(?:er|ed|emergency)\b", title, I):
        return False
    office = re.search(r"\b(?:records?|authori[sz]ation|prior auth\w*|approval|insurance|paperwork|forms?)\b", title, I)
    visit = cov.RETURN.search(title) or re.search(r"\b(?:visits?|appointments?|schedul\w+|book|arrange|set up|get (?:her|him|them)|seen|see)\b", title, I)
    if visit and not office:
        return not (CARE.search(title) or order_details._names(_SERVICES, f"refer to {title}"))
    return bool(office or CONTACT.search(title) and not re.match(r"\W*contact \w+ for\b", title, I))


# ---------- something taken and sent away ----------
_SPECIMEN = re.compile(r"\b(?:(?P<of>corneal|conjunctival|lid|eyelid|temporal artery|orbital|vitreous|aqueous|conjunctival|viral|fungal|bacterial) )?(?:(?:shave|punch|incisional|excisional|corneal|scraping) (?:and )?)?(?P<what>biops(?:y|ies|ied)|cultures?|cultured|patholog(?:y|ist)|path(?=\W*$)|histolog\w+|specimens?|swab(?:s|bed)?|pcr|plated)\b", I)
_TAKEN = re.compile(r"\b(?:done|taken|took|performed|sent|obtained|collected|plated|submitted|completed|biopsied|cultured|swabbed|plated)\b", I)
_HERE = re.compile(r"\b(?:today|od|os|ou|eyes?|eyelids?|lids?|cornea|corneal|conjunctiva\w*|orbit\w*|lash(?:es)?|canthus|brow|nodule|lesion|ulcer|infiltrate|chalazion|papilloma|shave|punch|temporal artery|caruncle|right|left|scrap\w*|vitreous|aqueous|(?:ac|vitreous) tap|contact lens)\b", I)
# not taken, not today, or not by us. When unsure nothing is written down.
_NOT_TAKEN = re.compile(r"\b(?:not|never|will|would|can|could|may|might|should|must|be|refer\w*|schedule\w*|plan(?:ned|s)?|need(?:s|ed)?|consider\w*|if|declin\w+|defer\w*|recommend\w*|discuss\w*|negative|positive|grew|grows|growth|show(?:ed|s)|came back|confirmed|result\w*|benign|reviewed|yesterday|next|tomorrow|"
                        r"(?:mon|tues|wednes|thurs|fri|satur|sun)day|consent\w*|forms?|tray|photos?|slides?|orders? sent|paperwork|healing|healed|site|outside|elsewhere|(?:at|in|by|from) (?:the |an |her |his |a )?(?:er|ed|emergency|hospital\w*|urgent care|dr|other|outside|mayo|dermatolog\w+|pulmonolog\w+|pediatrician|"
                        r"oculoplastic\w*|oncolog\w+|surgeon|doctor|(?:19|20)\d\d|january|february|march|april|june|july|august|september|october|november|december)|was told|she had|he had|had an?|mother|father|sister|brother|previous\w*|prior|ago|last|first visit|"
                        r"breast|lung|liver|skin|muscle|lip|dermatolog\w+|dentist|dr\.? \w+|blood(?! (?:and chocolate|agar))|throat|urine|nasal|bone|kidney|thyroid|colon|prostate|visual)\b|\bno (?:biops\w+|cultures?|growth|patholog\w+|specimen)", I)


def taken(text: str) -> list[tuple[str, str]]:
    """(title, eye) for each biopsy or culture the physician says was taken here today."""
    out: dict[str, str] = {}
    text = re.sub(r"\b(Dr|Mr|Mrs|Ms)\.", r"\1", text)
    for a, b in sr.sentences(text):
        s = _strip_head(" ".join(text[a:b].split()))
        if cov.QUESTION.search(s) or not _SPECIMEN.search(s):
            continue
        for p in re.split(r"[;](?=\s)|,(?! (?:and )?(?:sent|submitted|tolerated))(?=\s)|\b(?:but|then)\b", s):
            m = _SPECIMEN.search(p)
            if not m or not (_TAKEN.search(p) or re.search(r"\bpending\b", p, I) and _TAKEN.search(s)) or not (_HERE.search(p) or len(p.split()) <= 4 or re.search(r"\bsent to (?:the )?(?:path|lab)", p, I) and _HERE.search(s)) or _NOT_TAKEN.search(p) or cov.PAST.search(p) or re.match(r"\W*(?:send|sent) (?:to|the)", p, I) or re.match(r"specimen", m["what"], I) and not re.search(r"\blab|\bpatholog", p, I):
                continue
            what = "culture" if re.match("cultur|plated", m["what"], I) else "swab" if re.match(r"swab", m["what"], I) else "pcr test" if m["what"].lower() == "pcr" else "biopsy" if re.search(r"\bbiops", p, I) else "pathology"
            eyes = sr.sides(p) or sr.sides(s)
            out.setdefault(f"Result of the {(m['of'] or '').lower()} {what}".replace("  ", " ").replace("pcr", "PCR"), "OU" if len(eyes) == 2 else next(iter(eyes), "NA"))
    return list(out.items())


def fill(result, text: str, order) -> None:
    """After any provider: the result of what was taken today is on the list of orders, where the physician sees it and can take it off."""
    for title, eye in taken(cov.physician_words(text)):
        what = title.removesuffix(" test").split()[-1].lower()
        if not any(re.search(rf"\bresults?\b.*\b{what}|\b{what}\w*\b.*\bresults?\b" + ("" if what in ("culture", "swab", "pcr") else r"|\bpatholog|\bhistolog|\bhistopath"), o.title, I) for o in result.orders):
            result.orders.append(order(kind="test", title=title, eye=eye))
