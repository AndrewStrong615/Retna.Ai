"""Everyday questions about a KIND of entry: "When is her next appointment?", "Did she call?", "Has she ever had an OCT?", "Can I dilate her?" (the visit assistant; app/look_up.py calls it).

Before, such a question looked for its words, and "No entry holds the word appointment" is no answer. Here every row of that kind is listed by its day, and an empty list says what was counted
("no booking ahead, no return visit due and no open order here"), never what it means for the patient. Whole known wordings only. Pure: the public demo runs this same code.
Also `at_hand`: when nothing in the record holds the words of a question, the problem, medication and allergy lists stand there whole, so that the doctor can see at once what is on them.
"""
import datetime as dt
import re

from . import cds, look_up, redness, story, told_meds, urgent, who

I = re.I      # noqa: E741
_SHE, _HER, _ONE = r"(?:she|he|they|the patient|this patient)", r"(?:her|him|them|the patient|this patient)", r"(?:she|he|the patient|this patient)"
_THE = r"(?:(?:the|my|her|his|their|any|an|a|all|all the|all her|all his) )?"
_EVER = rf"(?:(?:has|have|does|do) {_SHE} (?:ever |already |yet )?(?:had|gotten|got|have)|did {_SHE} (?:ever )?(?:have|get)|(?:have|did) we (?:ever )?(?:done|do|have)|(?:is|are) there|do (?:we|you) have|how many|(?:show|list)(?: me)?|when did {_SHE} (?:last )?(?:have|get)|when did we (?:last )?do)"
_WHEN = r"(?:when (?:is|was|are)|what (?:is|was|are))"
_VISIT = r"(?:appointments?|visits?|follow[- ]?ups?(?: visits?| appointments?)?|return visits?|bookings?)"
_IN_EYE = r"(?: (?:in|on|of|for) (?:the |her |his |their )?(?:right|left|both|either) eyes?| (?:right|left) eye)?"
_LASTLY = r"(?:from |at |on )?(?:the )?last (?:time|visit)|before"
_SCAN = {"oct_macula": r"(?:macular? octs?|octs? (?:of the |of her |of his )?macula)", "oct_nerve": r"(?:(?:optic )?nerve octs?|octs? (?:of the |of her |of his )?(?:optic )?nerve|rnfl(?: octs?)?)", "oct": r"(?:octs?(?: scans?)?)",
         "visual_field": r"(?:(?:visual )?fields?(?: tests?)?|hvfs?|perimetry)", "fundus_photo": r"(?:(?:fundus |retinal? )?(?:photos?|pictures?|photographs?))", "outside_report": r"(?:outside reports?|reports? from outside)"}
_TEST = "|".join(_SCAN.values())
_BACK = r"(?:back|again|in)"
_OP = r"(?:(?:cataract|eye|glaucoma|retinal?|corneal?|lid) )?(?:surger(?:y|ies)|operations?|procedures?|phaco)"
_REGION = r"(?:back of (?:the |her |his )?eyes?|fundus|fundi|fundoscopy|funduscopic|retinas?|retinal|maculas?|maculae|macular|(?:retinal )?periphery|peripheral retinas?|vitreous|(?:retinal )?vessels|posterior (?:segments?|poles?))"
FORMS = [(k, re.compile(w, I)) for k, w in [
    ("ahead", rf"{_WHEN} {_THE}(?:next|upcoming|future|coming) {_VISIT}|{_THE}(?:next|upcoming|future|coming) {_VISIT}|when (?:is|are) {_SHE} (?:coming|due|scheduled|booked)(?: to (?:come|be seen))?(?: {_BACK})?(?: next)?|when (?:should|does|do|will|must) {_SHE} (?:need to )?(?:come|return|be seen|follow up)(?: {_BACK})?(?: next)?|"
              rf"(?:is|are) {_SHE} (?:booked|scheduled)(?: (?:for )?(?:anything|{_THE}{_VISIT}|again|to come back))?|(?:does|do|has|have) {_SHE} (?:have|got|an?) ?{_THE}(?:next |upcoming |future )?(?:{_VISIT}|visit booked|appointment booked)(?: (?:booked|scheduled|ahead|coming up|coming))?|(?:is|are) there {_THE}(?:next |upcoming |future ){_VISIT}|"
              rf"when (?:should|do|will|must) (?:i|we) see {_HER} (?:again|back|next)|when (?:is|are) {_SHE} (?:next )?due (?:for|to have) {_THE}(?:next )?(?:{_TEST}|dilated exam|dilation|exam|eye exam|check ?up|injections?|follow[- ]?up)|(?:is|are) {_SHE} (?:over)?due (?:for|to have) {_THE}(?:next )?(?:{_TEST}|dilated exam|dilation|exam|eye exam|check ?up|injections?|follow[- ]?up)|{_WHEN} {_THE}(?:next|return) (?:{_TEST}|dilated exam|injections?)(?: due)?"),
    ("calls", rf"(?:did|has|have) {_SHE} (?:ever )?call(?:ed)?(?: (?:us|in|the office|the clinic|recently|lately|since(?: the)?(?: last)? visit))?|(?:(?:are|were) there )?(?:any |the |her |his |all |show |list )*(?:phone |telephone |patient )?calls(?: (?:from {_HER}|on file|lately|recently))?|(?:(?:has|have) there been )?any (?:phone )?calls|when did {_SHE} (?:last )?call|what did {_SHE} (?:call about|say on the phone)|why did {_SHE} call|{_THE}(?:last|recent|latest) (?:phone )?calls?"),
    ("orders", rf"(?:what|which)? ?(?:did|have) (?:we|i) (?:ever )?(?:order(?:ed)?|refer(?:red)? {_HER})(?: anything| something| any tests?)?(?: (?:for {_HER}|last time|(?:at )?(?:the )?last visit|the last time))?|what (?:was|has been|were) ordered(?: last time| last visit| at the last visit)?|(?:what|which) (?:tests|orders|referrals|labs) (?:were|have been|did we|have we|did i|have i) ?(?:ordered|order|sent|send|made|make)?(?: last time| last visit)?|"
               rf"(?:(?:show|list)(?: me)? )?{_THE}(?:orders|referrals|orders and referrals|lab orders|tests ordered)(?: on file)?|(?:are|is|did) {_THE}(?:lab|test|blood|culture|biopsy|pathology|blood test|imaging|mri|ct) ?(?:results?|work|tests?|reports?|scans?)? (?:back|in|here|come back|come in|ready)(?: yet)?|(?:are|is|have|did) {_THE}(?:labs|results|cultures) (?:back|in|here|come back|come in|ready)(?: yet)?|{_THE}(?:lab|test|blood) results|did {_THE}(?:results?|labs?) come (?:back|in)|(?:any )?(?:results?|labs?) back(?: yet)?|"
               rf"(?:was|has|were|is|have) {_SHE} (?:ever )?(?:been )?referred(?: (?:to )?(?:anyone|anybody|someone|somebody|elsewhere|out))?|what did (?:the |her |his )?(?:(?:retina|retinal|cornea|corneal|glaucoma|oculoplastics?|plastics|neuro(?:logy|-ophthalmology)?|other|outside|referral) ?)?(?:specialist|surgeon|consultant)(?:'s| s)? (?:say|write|find|report|recommend|do|report say|letter say)|(?:is|are|do we have) there {_THE}(?:letters?|reports?|notes?|answers?) (?:back )?from (?:the |her |his |another )?(?:specialist|surgeon|pcp|primary care(?: doctor| physician)?|retina(?:l)?(?: specialist| doctor)?|other doctors?)"),
    ("stopped", rf"(?:what|which) (?:eye )?(?:drops?|medications?|medicines?|meds|drugs) (?:has {_ONE} |have they |did {_ONE} )(?:already )?(?:failed?|stop(?:ped)?|come off|came off|not tolerated?|quit)|(?:what|which) (?:eye )?(?:drops?|medications?|medicines?|meds|drugs) (?:were|was|have been|did (?:we|i)|have (?:we|i)) (?:stop(?:ped)?|discontinue[d]?|tak(?:e|en) off)|"
                rf"what (?:has {_ONE}|did {_ONE}) (?:failed?|not tolerate[d]?)|(?:(?:show|list)(?: me)? )?{_THE}(?:stopped|discontinued|failed|past|previous|old|former) (?:eye )?(?:drops|medications|medicines|meds|drugs)|(?:any|which|what) (?:eye )?(?:drops?|medications?|medicines?|meds|drugs) (?:that )?{_ONE} (?:could not|couldn't|can not|cannot|can't|did not|didn't) tolerate|has {_ONE} failed (?:any )?(?:drops?|medications?|treatments?|anything)"),      # "which pressure drops": may_have.py knows that kind
    ("glasses", rf"(?:what(?: is|'s| was| are)? )?{_THE}(?:last |current |latest |most recent |old )?(?:glasses|spectacles?|eyeglass(?:es)?|contact lens|contacts?|glasses or contact lens) ?(?:prescriptions?|rx|numbers|power|measurements?)|(?:what(?: is|'s| was)? )?{_THE}(?:last |current |latest |previous |most recent )?(?:refractions?|manifest(?: refraction)?|mrx)|(?:did|has|have) {_THE}(?:(?:glasses|spectacle|eyeglass) (?:prescriptions?|rx)|refractions?|glasses) changed?|"
                rf"when did {_SHE} (?:last )?(?:get|have) {_THE}(?:new |last )?(?:glasses|glasses prescription|refraction)|when (?:was|were) {_THE}(?:last )?(?:glasses(?: prescription)?|refraction) ?(?:written|prescribed|made|done|changed)?|(?:does|do) {_SHE} (?:have|wear) (?:glasses|contacts?|contact lenses|a glasses prescription)"),
    ("dilated", rf"(?:was|were|has|have|did) {_SHE} (?:ever )?(?:been |get )?dilated?(?: (?:last time|(?:at )?(?:the )?last visit|the last time|before|here|this year))?|when (?:was|were) {_SHE} (?:last )?dilated(?: last)?|when (?:was|is) {_THE}(?:last |latest )?(?:dilated (?:exam|fundus exam|eye exam|retinal exam)|dilation|dfe)|{_THE}last (?:dilated (?:exam|fundus exam|eye exam)|dilation|dfe)|when did (?:i|we) (?:last )?dilate {_HER}(?: last)?"),
    ("drops", rf"(?:can|may|should|could) (?:i|we|you|{_SHE}) (?:be )?dilated?(?: {_HER})?(?: today| now)?|(?:is it |is it ok |is it okay |ok |okay |safe )+to dilate(?: {_HER})?(?: today| now)?|(?:any |is there (?:any|a) )(?:reason|problem|risk)s? (?:not to|with|against|in) dilat(?:e|ing|ion)(?: {_HER})?|(?:does|do) {_SHE} have (?:a )?narrow angles?|narrow angles?|are {_THE}angles? (?:narrow|open)|is {_THE}angle (?:narrow|open)|(?:can|may) (?:i|we) give {_HER} (?:the )?dilating drops"),
    ("treated", rf"what (?:post[- ]?op day|pod) (?:is|are) {_SHE}|how many (?:days|weeks|months) post[- ]?op(?:erative)?|(?:any |past |previous )?(?:eye |ocular )?(?:surgery|operation)|(?:did {_SHE} have|how many) (?:any |eye )?(?:surger(?:y|ies)|operations?)(?: (?:has {_ONE} had|did {_SHE} have|before|here))?|(?:what|which|how many) (?:day|week|month)s? (?:post[- ]?op(?:erative(?:ly)?)?|after (?:the |her |his )?{_OP}) (?:is|are) (?:{_SHE}|we)(?: (?:today|now|at))?|(?:is|are) {_SHE} (?:still )?post[- ]?op(?:erative)?|how (?:long|many (?:days|weeks|months|years)) (?:ago )?(?:was|since|has it been since|is it since|have passed since|did {_SHE} (?:have|get)) {_THE}(?:last )?{_OP}(?: (?:done|ago))?|"
                rf"when (?:was|were|did {_SHE} (?:last )?(?:have|get)) {_THE}(?:last |latest |first )?{_OP}(?: done)?|(?:has|have) {_SHE} (?:ever )?had (?:any )?(?:eye |ocular )?(?:surger(?:y|ies)|operations?|procedures?)(?: (?:before|here|done|on (?:her|his|their) eyes?))?|(?:(?:show|list)(?: me)? )?{_THE}(?:past |previous |prior |old )?(?:eye |ocular |surgical )?(?:surgeries|operations|procedures)|{_THE}(?:past |previous )?(?:eye |ocular )?(?:surgical|surgery) history|(?:what|which) (?:eye )?(?:surger(?:y|ies)|operations?|procedures?) (?:has {_ONE}|have they|did {_SHE}) (?:had|have)(?: done)?"),
    ("reasons", rf"what were {_THE}(?:chief )?complaints|(?:what (?:was|were) )?{_THE}(?:last |previous |past |earlier |old )(?:chief )?complaints?|what (?:did|was) {_SHE} (?:complain(?:ing)?|report(?:ing)?|come (?:in )?for)(?: (?:about|of))?(?: (?:(?:the )?last time|(?:at )?(?:the )?last visit|before))?|(?:why|what) (?:was|did) {_SHE} (?:here|seen|in|come(?: in)?|come here)(?: for)? (?:the )?last(?: time| visit)?|what brought {_HER} (?:in|here) (?:the )?last(?: time| visit)?|"
                rf"what (?:was|were) {_THE}reasons? (?:for|of) {_THE}(?:last|previous|earlier|past) visits?|what (?:symptoms|complaints) (?:did|has|have|does) {_SHE} (?:have|had|report(?:ed)?)(?: (?:(?:the )?last time|(?:at )?(?:the )?last visit|before|so far))?"),
    ("refills", rf"{_THE}(?:last |latest )?refills?|when did (?:we|i) last refill(?: anything)?|(?:has|have) {_SHE} (?:run out|asked for a refill)(?: of {_THE}(?:drops?|meds|medications?|medicines?))?|what was prescribed(?: (?:last time|last visit|at the last visit))?|(?:when (?:was|were)|what (?:was|were)) {_THE}(?:last |latest )?refills?(?: (?:given|sent|ordered|done))?|(?:did|have) (?:we|i|you) (?:ever )?refill(?:ed)?(?: (?:anything|something|{_THE}(?:drops?|meds|medications?|medicines?)))?(?: (?:last time|last visit|recently|lately))?|(?:any|how many) refills?(?: (?:left|on file|lately|recently|does {_SHE} have(?: left)?|(?:are|is) (?:there|left)))?|"
                rf"(?:does|do|did) {_SHE} (?:need|have|want|ask for|get) {_THE}refills?(?: left)?|(?:is|are|did) {_SHE} (?:run(?:ning)? (?:out|low)(?: (?:of|on) {_THE}(?:drops?|meds|medications?|medicines?))?|(?:out|low) (?:of|on) {_THE}(?:drops?|meds|medications?|medicines?))|"
                rf"what (?:did|have) (?:we|i) (?:last )?prescribed?(?: {_HER})?(?: (?:last time|last visit|at the last visit|so far|the last time))?|(?:did|have) (?:we|i) prescribed? (?:anything|something)(?: (?:last time|last visit))?|when did {_SHE} (?:last )?(?:get|have) {_THE}(?:last )?refills?"),
    ("billed", rf"what (?:did|have) (?:we|i) (?:bill(?:ed)?|code[d]?|charge[d]?)(?: (?:for )?(?:(?:the )?last time|(?:at )?(?:the )?last visit|{_HER}))?|(?:what|which) (?:was|were|is|are) {_THE}(?:last )?(?:billing |visit |diagnosis |icd(?:[- ]?10)? |cpt )?codes?(?: (?:last time|(?:at |for )?(?:the )?last visit|used|billed))?|"
               rf"(?:what|which) (?:billing |visit |diagnosis |icd(?:[- ]?10)? |cpt )?codes? (?:did|have) (?:we|i) (?:use[d]?|bill(?:ed)?)(?: (?:last time|(?:at )?(?:the )?last visit))?|what was billed(?: (?:last time|(?:at )?(?:the )?last visit))?|{_THE}(?:last |previous )?(?:billing|diagnosis|cpt|icd(?:[- ]?10)?|visit) codes?"),
    ("letters", rf"(?:did|was|were|has|have|is|are) {_THE}(?:last )?letters? (?:already |been |yet )*(?:go|gone|went|sent|mailed|faxed|written|printed|finished|ready|done)(?: out)?(?: yet)?|(?:did|have) (?:we|i) (?:ever )?(?:send|sent|write|written|wrote|mail(?:ed)?|fax(?:ed)?) {_THE}letters?(?: to {_THE}(?:doctors?|pcp|primary(?: care)?(?: doctor| physician)?|other doctors?|referring doctor|gp|specialist))?|"
                rf"(?:(?:show|list)(?: me)? )?(?:any |all |the |her |his )*letters(?: (?:sent|on file|we (?:sent|wrote)))?|(?:when |what )?did (?:we|i) (?:last )?write (?:to )?{_THE}(?:pcp|primary care(?: doctor| physician)?|referring doctor|other doctors?)"),
    ("planned", rf"(?:did|have|has) (?:we|i|{_SHE}|everyone|everybody|they) (?:do|did|done|follow(?:ed)?|finish(?:ed)?|complete[d]?) (?:what|everything|all|all that|the things) (?:(?:that )?(?:we|i) |was |were )?(?:had )?(?:plan(?:ned)?|want(?:ed)?|ask(?:ed)?(?: for)?|order(?:ed)?)(?: (?:{_LASTLY}))?|"
                rf"(?:did|have|has) (?:we|i|{_SHE}) (?:do|done|follow(?:ed)?|carr(?:y|ied) out|finish(?:ed)?|complete[d]?) {_THE}(?:last )?plan(?: (?:from )?(?:{_LASTLY}))?|(?:was|is|has) {_THE}(?:last )?plan (?:been )?(?:done|followed|carried out|completed?|finished)(?: yet)?|"
                rf"what (?:became|happened|came) (?:of|to|with) {_THE}(?:last )?plan(?: (?:from )?(?:{_LASTLY}))?|what did (?:we|i) plan(?: (?:for {_HER}|{_LASTLY}))*(?: and what (?:was|got|is|did we) (?:done|do))?|what was (?:planned|supposed to happen)(?: (?:{_LASTLY}))?|(?:did|has|have|was) (?:anything|any of the things|everything) (?:(?:that )?(?:we|i) )?(?:had )?(?:ordered|planned|asked for) (?:get |been |actually )*done(?: yet)?"),
    ("lens", rf"(?:is|are) {_SHE} (?:(?:still|already) )?(?:pseudo ?|a)?phakic{_IN_EYE}|(?:is|are) {_THE}(?:right|left|other|both) eyes? (?:pseudo ?|a)?phakic|(?:does|do|did|has|have) {_SHE} (?:still )?(?:have|had|got|get) (?:(?:a|an|any|her own|his own|the|her|his|their) )?(?:natural lens|own lens|artificial lens(?:es)?|lens implants?|intraocular lens(?:es)?|implants?|iols?|cataracts?|toric lens|multifocal lens){_IN_EYE}|"
             rf"(?:what|which) (?:kind of |type of )?(?:lens|iol|implant)(?:es|s)? (?:does|do|did) {_SHE} (?:have|get)|(?:how (?:bad|dense|advanced|big) (?:is|are)|how (?:is|are)) {_THE}(?:cataracts?|lens(?:es)?){_IN_EYE}(?: now)?|(?:any|{_THE}) ?(?:cataracts?|lens(?:es)?|lens status|implants?|iols?)(?: (?:history|findings?|over time))?{_IN_EYE}|"
             rf"(?:is|are) {_THE}(?:cataracts?|lens(?:es)?) (?:getting )?(?:worse|clear|dense|the same|stable|visually significant)|(?:has|have) {_SHE} (?:ever )?had (?:{_THE})?(?:cataract (?:surgery|operation|extraction)|cataracts? (?:out|removed|done)|lens replaced){_IN_EYE}|did {_SHE} (?:ever )?(?:have|get) {_THE}(?:cataract (?:surgery|operation|extraction)|cataracts? (?:out|removed|done)){_IN_EYE}|(?:is|are|were|was) {_THE}cataracts? (?:out|removed|done)(?: yet)?"),
    ("disc", rf"(?:what(?: is|'s| was| are| were)? |how (?:is|are|was|were) )?{_THE}(?:last |latest |previous )?(?:(?:cup|c)(?: ?/ ?| to | |-to-)(?:disc|disk|d)(?: ratios?)?|cd ratios?|cups?|cupping|optic (?:nerves?|discs?|disks?)|nerves?|discs?|disks?)(?: (?:history|over time|ratios?|last time|look(?:ing|ed)?|doing|now|today))*{_IN_EYE}|how (?:does|do|did) {_THE}(?:cups?|cupping|optic nerves?|nerves?|discs?|disks?) look(?: last time| now| today)?|"
             rf"(?:did|has|have) {_THE}(?:cups?|cupping|optic nerves?|nerves?|discs?|disks?|c/?d)(?: ratios?)? (?:ever )?(?:change[d]?|gotten worse|got worse|worsen(?:ed)?|progress(?:ed)?|grown?)(?: (?:since|over).{{3,30}})?|(?:is|are) {_THE}(?:cups?|cupping|optic nerves?|nerves?|discs?|disks?) (?:getting )?(?:worse|stable|bigger|the same|changing|progressing)"),
    ("back", rf"(?!(?:how(?: is| has|'s)|did|has|is|what (?:did|does|do)) retina\b(?! (?:look|exam|flat|attached)))(?:(?:what(?: is|'s| was| are| were)? |how (?:is|are|was|were) |(?:show|list)(?: me)? )?{_THE}(?:last |latest |previous )?(?:right |left )?{_REGION}(?: (?:exams?|examinations?|findings?|status))?(?: (?:history|over time|like|look(?:ing|ed)?|doing|now|today|last time|before|(?:at |from )?(?:the )?last visit))*(?:{_IN_EYE}| o[dsu])(?: last time)?|(?:what did|how was|how were|show(?: me)?) {_THE}(?:last |latest )?(?:DFE|dilated (?:eye )?(?:exam|examination))(?: (?:show|look|like|last time))*{_IN_EYE}|(?:are there |is there |does {_SHE} have |has {_SHE} (?:ever )?had )?(?:any |a )(?:problems?|issues?|trouble|disease) (?:with|in|of) {_THE}{_REGION}|"
             rf"(?:how|what) (?:does|do|did) {_THE}(?:last )?{_REGION}(?: exams?)? (?:look|looked|look like|show|say)(?: like)?(?: (?:last time|now|today|before|at the last visit))?|(?:is|are|was|were) {_THE}(?:right |left )?{_REGION} (?:still )?(?:ok|okay|normal|flat|attached|healthy|stable|dry|wet|clear|worse|better|the same)(?: (?:last time|now|today|before))?|"
             rf"(?:did|has|have) {_THE}{_REGION} (?:ever )?(?:change[d]?|gotten worse|got worse|worsen(?:ed)?|progress(?:ed)?)(?: since.{{3,30}})?|(?:are there |is there |does {_SHE} have |has {_SHE} (?:ever )?had )?(?:any |a )(?:known )?(?:retinal?|macular?|fundus|vitreous) (?:findings?|disease|problems?|issues?|pathology|trouble|history)|what did (?:we|i) (?:see|find) (?:in|on|at) {_THE}(?:last )?{_REGION}(?: exam)?(?: last time)?)"),
    ("pupils", rf"(?:which|what) eye (?:has|had) {_THE}(?:r?apd|afferent (?:pupillary )?defect)|(?:is|are|was|were) {_SHE} perr?la?|(?:is|are|was|were) {_THE}pupils? (?:checked|tested|examined|written down)(?: (?:today|last time))?|how (?:big|large|small|wide) (?:is|are|was|were) {_THE}pupils?(?: (?:today|now|last time))?|(?:does|do|did) {_THE}pupils? react(?: to light)?(?: (?:equally|today|now|last time))?|(?:does|did) {_SHE} have (?:equal|unequal|uneven|normal|irregular|small|large) pupils?|"
               rf"(?:what(?: is|'s| was| are| were)? |how (?:is|are|was|were) |(?:show|list)(?: me)? )?{_THE}(?:last |latest |previous )?pupils?(?: (?:exams?|examinations?|findings?|sizes?|reactions?|status))?(?: (?:history|like|doing|now|today|last time|before|(?:at |from )?(?:the )?last visit))*{_IN_EYE}|"
               rf"(?:is|are|was|were) {_THE}pupils? (?:ok|okay|normal|equal|round|reactive|fixed|irregular|the same|different|equal and reactive|equal and round|sluggish|large|small|big|uneven|unequal)(?: (?:last time|now|today|before))?|how (?:does|do|did) {_THE}pupils? (?:look|react)(?: (?:last time|now|today|before))?|"
               rf"(?:(?:is|was) there |(?:does|did|do) {_SHE} (?:ever |still |already )?have |(?:has|have) {_SHE} (?:ever |already )?had |(?:do|did) (?:we|i) (?:ever )?(?:see|note|find) )?(?:any |an? |the |no )?(?:r?apd|(?:relative )?afferent (?:pupil(?:lary)? )?defect|marcus gunn(?: pupil)?|anisocoria)(?: (?:last time|now|today|before|noted|on file|ever))*{_IN_EYE}(?: (?:last time|now|today|before))?"),
    ("keeping", rf"(?:has|have) {_SHE} (?:really |actually )?been (?:taking|using) {_THE}(?:eye )?(?:drops?|meds|medications?|medicines?)(?: (?:every day|daily|regularly|as prescribed|as directed|correctly|right|properly))?|(?:does|do|did) {_SHE} (?:always |usually |ever )?show up(?: for {_THE}{_VISIT})?|(?:is|are) {_SHE} (?:a |an )?(?:frequent |chronic )?no[- ]shows?(?: patient)?|how many {_VISIT} (?:did|has|have) {_SHE} miss(?:ed)?|(?:can|could) {_SHE} afford {_THE}(?:eye )?(?:drops?|meds|medications?|medicines?)|"
                rf"(?:did|does|do|has|have) {_SHE} (?:ever |often |always |usually )?(?:miss(?:ed)?|skip(?:ped)?|cancel(?:led|ed)?|no[- ]show(?:ed)?|keep|kept)(?: {_THE}(?:last |many |some )?(?:{_VISIT}|drops?|doses?|medications?|medicines?|meds))?(?: (?:often|a lot|ever|before|last time))?|(?:how often|how many times) (?:did|does|do|has|have) {_SHE} (?:miss(?:ed)?|skip(?:ped)?|cancel(?:led|ed)?|not come)(?: .{{3,30}})?|"
                rf"(?:any|{_THE}|show )?(?:missed|cancelled|canceled|skipped) (?:{_VISIT}|drops?|doses?)|(?:any |all |the )?(?:no[- ]?shows?|cancellations?)|how many (?:no[- ]?shows?|(?:missed|cancelled) {_VISIT})(?: .{{3,30}})?|(?:is|was|are|has|have) {_SHE} (?:been )?(?:not |non-?)?(?:compliant|adherent|noncompliant|reliable)(?: with {_THE}(?:drops?|medications?|meds|treatment|{_VISIT}))?|"
                rf"(?:how is )?{_THE}(?:compliance|adherence)(?: history| with {_THE}(?:drops?|medications?|meds|treatment))?|(?:is|are) {_SHE} (?:really |actually )?(?:taking|using) {_THE}(?:eye )?(?:drops?|meds|medications?|medicines?) (?:every day|daily|regularly|as prescribed|as directed|correctly|right|properly)|(?:does|do) {_SHE} (?:really |actually )?(?:take|use) {_THE}(?:eye )?(?:drops?|meds|medications?|medicines?) (?:every day|daily|regularly|as prescribed|as directed|correctly|right|properly)|(?:does|do) {_SHE} forget (?:to (?:take|use) )?{_THE}(?:drops?|meds|medications?|medicines?|doses?|{_VISIT})"),
    ("glasses", rf"what(?: is|'s| was) {_THE}(?:add|reading add|reading power|cylinder|axis|sphere)|(?:does|do) {_SHE} (?:need|use|wear|have|want) {_THE}(?:new |any )?(?:glasses|contacts?|contact lens(?:es)?|readers|reading glasses|bifocals|progressives)|(?:did|have) (?:we|i) (?:ever )?(?:prescribed?|writ(?:e|ten)|wrote|give|given|change[d]?) {_THE}(?:new )?(?:glasses|glasses prescription|contacts?|contact lens(?:es)?)(?: (?:for {_HER}|{_LASTLY}))?"),
    ("orders", rf"(?:did|has|have) {_SHE} (?:ever |already |actually )?(?:see|seen|go to|gone to|get to|make it to|made it to|visit(?:ed)?|been to) {_THE}(?:retina|retinal|cornea|corneal|glaucoma|oculoplastics?|plastics|neuro(?:logy|-ophthalmology)?|other|outside|referral)? ?(?:specialist|surgeon|consultant)(?: yet)?|(?:did|has|have) {_SHE} (?:ever |already |actually )?(?:see|seen|go to|gone to|visit(?:ed)?|been to) {_THE}(?:retina|retinal|cornea|corneal|glaucoma|oculoplastics?|plastics|neuro(?:logy|-ophthalmology)?|outside) (?:doctor|clinic|people)(?: yet)?|"
               rf"(?:is|was|are|were|has|have) {_THE}(?:referrals?|orders?|labs?|blood ?work|biopsy|pathology|mri|ct) (?:been )?(?:done|completed?|finished|sent|made|scheduled)(?: yet)?|what (?:became|happened|came) (?:of|to|with) {_THE}(?:referrals?|orders?|biopsy|labs?|mri|ct)"),
]]
_NOTHING = {k: [] for k in ("medications", "problems", "allergies", "treatments", "imaging", "calls", "tasks", "appointments", "recalls", "encounters")}
_SCANS = [(k, re.compile(rf"(?:{_EVER} |when (?:was|were) )?{_THE}(?:(?:last|latest|previous|earlier|old|prior|other) )?{w}(?: (?:done|taken|here|before|on file|with us|ever|made|yet|last time|(?:has|have|did) {_SHE} (?:had|have)|(?:have|did) we (?:done|do|have)))*", I)) for k, w in _SCAN.items()]
_SCANS += [(k, re.compile(rf"(?:did|has|have) {_SHE} (?:ever |already |actually )?(?:do|done|get|gotten|complete[d]?|finish(?:ed)?) {_THE}{w}(?: (?:that )?(?:we|i) (?:have |had )?(?:order(?:ed)?|ask(?:ed)? for|want(?:ed)?))?(?: yet)?|(?:was|were|is|are|has|have) {_THE}{w} (?:ever |been |already )*(?:done|taken|finished|completed?)(?: yet)?", I)) for k, w in _SCAN.items()]
_BARE = re.compile(rf"(?:(?:the|her|his|their|all) )?(?:(?:last|latest|previous|earlier|old|prior|other) )?(?:{_TEST})", I)      # "last OCT", "photos": looked for as before
_NAMES = {**look_up.KINDS, "oct": "OCT"}
MOST = 300          # a row that is cut off looks as if there were none


def understand(question: str) -> str | None:
    t = story._plain(question)
    if k := next((k for k, rx in FORMS if rx.fullmatch(t)), None):
        return k
    return None if _BARE.fullmatch(t) else next((f"scan:{k}" for k, rx in _SCANS if rx.fullmatch(t)), None)


def _row(on, title: str, text: str, eye: str | None = None) -> dict:
    return {"on": str(on) if on else None, "title": title + (f", {look_up.EYES[eye]}" if eye in look_up.EYES else ""), "text": text}


def _of(entries, *titles, newest: bool = True) -> list:
    return sorted((e for e in entries if e.title in titles), key=lambda e: (-(e.on or dt.date.min).toordinal() if newest else (e.on or dt.date.max).toordinal(), e.title, e.text, e.eye or ""))


def _pages(chart: dict) -> list[tuple]:
    """The signed visits, newest first: (visit, its boxes, its corrections)."""
    signed = sorted((v for v in chart["encounters"] if v["status"] in ("signed", "billed")), key=lambda v: (v["date_of_service"], str(v["encounter_id"])), reverse=True)
    return [(v, *look_up._of_visit(v, [n for n in chart["notes"] if n["encounter_id"] == v["encounter_id"]], chart)) for v in signed]


def _blocks(pages, want) -> list[list[dict]]:
    """The boxes and corrections `want` takes, one block per visit, one row per box and eye. Whatever is shown of a corrected note has all its corrections right behind it."""
    out = []
    for v, lines, fixes in pages:
        rows = [_row(v["date_of_service"], e.title, e.text + (" (that note was corrected later)" if fixes else ""), e.eye) for e in lines if want(e)]
        if rows or any(want(look_up.Entry("Correction", f["text"])) for f in fixes):
            out.append(rows + [_row(f["on"], f"Correction of the note of {look_up._on(v['date_of_service'])}", f["text"]) for f in fixes])
    return out


def _boxes(pages, want) -> list[dict]:
    return [r for b in _blocks(pages, want) for r in b]


def _ahead(chart, today, entries, pages):
    booked = [_row(e.on, e.title, e.text) for e in _of(entries, "Booked visit", newest=False)]
    rows = [_row(e.on, e.title, e.text) for e in _of(entries, "Return visit, not booked", newest=False)]
    since = max((str(v["date_of_service"]) for v, *_ in pages), default="")      # whoever asks what is ahead should know why nothing is
    rows += [_row(e.on, e.title, e.text) for e in _of(entries, "Missed appointment (no-show)", "Left without being seen") if since < str(e.on) <= str(today)]
    rows += [{**r, "title": r["title"].replace("Next visit", "Written at the last signed visit, next visit")} for r in _boxes(pages[:1], lambda e: e.title == "Next visit")]
    orders = [_row(None, "Open order or referral", text) for text in story.open_tasks(chart, today, ("order", "referral"))]
    over = sorted(look_up._day(a["starts_at"]) for a in chart["appointments"] if a["status"] == "scheduled" and look_up._day(a["starts_at"]) < today)
    none = None if booked else "No booking ahead." if rows or orders else "No booking ahead, no return visit due and no open order in this record."
    return "What is ahead", booked + rows, none, [f"What became of the booking of {look_up._on(d)} is not written down." for d in over], orders


def _calls(chart, today, entries, pages):
    rows = []
    for c in sorted(chart["calls"], key=lambda c: (c["taken_at"], c["said"]), reverse=True):      # each with its own state: two calls of one day may begin with the same words
        for e in look_up._of_chart({**_NOTHING, "calls": [c]}, today):
            rows.append(_row(e.on, e.title, e.text + (f" ({story.CALLS[c['state']]})" if c.get("state") in story.CALLS else "")))
    return "Calls written down here", rows, "No phone call is written down in this record.", []


def _task(t: dict, title: str) -> dict:
    """A piece of work with what became of it."""
    on, off, why = look_up._day(t.get("created_at")), look_up._day(t.get("done_at")), t.get("resolution") or ""
    state = "still open" if t["status"] == "open" else f"{'done' if t['status'] == 'done' else 'not done'}{f' on {look_up._on(off)}' if off else ''}{f': {why}' if why else ''}"
    return _row(on or off, title, f"{t['title']}. {state[0].upper()}{state[1:]}", None if story._EYES.search(t["title"]) else t.get("eye"))


def _newest(rows: list[dict]) -> list[dict]:
    return sorted(rows, key=lambda r: (r["on"] or "", r["title"], r["text"]), reverse=True)


# What a question about an order may name, and every way to speak of it: it was often done elsewhere, and then it stands in words alone.
_THINGS = [(name, re.compile(asked, I), re.compile(said, I)) for name, asked, said in [
    ("a biopsy", r"\bbiops|\bpathology", r"\bbiops|\bpathol|\bhistol|\bcytol|\bspecimen"), ("an MRI or CT", r"\bmri\b|\bct\b", r"\bMRI\b|\bMRA\b|\bCTA?\b|\bmagnetic|\bcat scan|\bimaging\b|\bneuro-?imag"),
    ("a blood test or a culture", r"\blabs?\b|\bblood|\bculture", r"\blabs?\b|\blaborator|\bblood (?:work|tests?|counts?|draw)|\bcultur|\bESR\b|\bCRP\b|\bCBC\b|\bA1C\b|\bACE\b|\bRPR\b|\bHLA|\bquantiferon|\bPCR\b|\bswab|\bgram stain|\bscraping"),
    ("a specialist", r"\b(?:specialist|surgeon|consultant|doctor|clinic|people)\b", r"\bspecialist|\bsurgeon|\bconsult|\bDr\b|\bdoctor|\bseen (?:by|at)\b|\bsaw\b|\brefer|\bclinic\b|\b(?:retina|cornea|glaucoma|neuro\w*|oculoplastic\w*|plastics) (?:service|group|department|associates|visit|appointment|appt|eval\w*)")]]


def _orders(chart, today, entries, pages, question=""):
    rows = []
    for t in chart["tasks"]:
        if t["kind"] == "clinical" and t["status"] == "open" and t["title"].startswith("Read the "):
            rows.append(_row(look_up._day(t["created_at"]), "Waits to be read", t["title"], None if story._EYES.search(t["title"]) else t.get("eye")))
        if t["kind"] in ("order", "referral"):
            rows.append(_task(t, "Order" if t["kind"] == "order" else "Referral"))
    report = look_up.KINDS["outside_report"]
    rows += [_row(e.on, e.title, e.text, e.eye) for e in _of(entries, report)]
    thing = next(((name, said) for name, asked, said in _THINGS if asked.search(question)), None)
    if thing:
        name, rx = thing
        about = [r for r in rows if rx.search(r["text"])]
        here = {(r["title"], r["text"]) for r in rows}
        about = _newest(about) + [r for r in _merged(_speaks(rx, chart, today, entries, pages, (report,), but=("order", "referral"))) if (r["title"], r["text"]) not in here and not (r["title"] == "Task" and r["text"].startswith("Read the ") and r["text"].endswith("Still open"))]
        rest = _newest([r for r in rows if r not in about])
        return f"What speaks of {name}{', then the other orders, referrals and outside reports' if about and rest else ''}" if about else "Orders, referrals and outside reports, newest first", about + rest, f"No order, no referral and no outside report in this record, and no entry speaks of {name}.", [] if about or not rest else [f"No entry here speaks of {name}."]
    return "Orders, referrals and outside reports, newest first", _newest(rows), "No order, no referral and no outside report in this record.", []


# Whatever speaks of an operation, a laser or an injection: one done elsewhere, or only planned, stands in words alone. It only ADDS rows, and no such list is ever whole: an empty answer names what was looked for.
_SURGERY = re.compile(r"\bsurg|\bsx\b|\boperat(?:ion|ed|ive)|\bpost[- ]?op|\bPOD ?#?\d|\bPO[DWM] ?#?\d|\bphaco|\bpseudophak|\baphak|artificial lens|\b(?:PC|AC|CE)[- /]?IOL|\bIOLs?\b|\bimplant|ectom(?:y|ies|i[sz]ed)\b|otom(?:y|ies)\b|plasty\b|\bLASI?K|\bLASEK|\bPRK\b|\bRK\b|\bCE\b|\bMIGS\b|stents?\b|\bshunt|\btubes?\b|\bblebs?\b|\bbuckle"
                      r"|\bgraft|\btransplant|cross[- ]?linking|\brepair|\bremoved\b|\bremoval|\bextract|\bcat(?:aract)? ext|retinopexy|\btrabs?\b|\bvalve|\bAhmed|\bBaerveldt|\bXen\b|\bcryo|prosthe|enucleat|eviscerat|silicone oil|\bplugs?\b|lens exchange|\bsutures?\b|corrected as a (?:child|baby)|\blaser|status post|\bs/p\b|\bprocedure"
                      r"|\b(?:DSA?EK|DMEK|DALK|PKP?|DCR|YAG|SLTs?|ALTs?|LPIs?|PIs?|PRP|CXL|T?PPV|EVP|I-?Stent)\b|\binject(?:ions?|ed)\b|\bshots?\b|\b(?:avastin|eylea|lucentis|vabysmo|beovu|ozurdex|iluvien|aflibercept|bevacizumab|ranibizumab|faricimab|triamcinolone|triesence)\b", I)
_REFILL = re.compile(r"\brefill|\brenew|\bran out|\brun(?:ning)? (?:out|low)|\bout of (?!town|the |state|pocket|focus|work)|\bsamples?\b|\bprescri|\bno more drops|\b(?:lost|ran through|finished) (?:the |her |his |their )?(?:drops?|bottles?|medic\w+)", I)
_LETTER = re.compile(r"\bletters?\b(?! (?:chart|size|on the))|\bwrote to\b|\bwrite to\b", I)


def _ago(on, today) -> str:
    n = (today - on).days
    return "a day still to come" if n < 0 else x if "day" in (x := who._ago(on, today)) else f"{x}, {n} days"


_NAMED = {"order": "Order", "referral": "Referral", "rx": "For the pharmacy", "letter": "Letter"}


def _speaks(rx, chart, today, entries, pages, skip=(), also=lambda e: False, but=()) -> list[list[dict]]:
    """Every place of the record whose words `rx` takes, in blocks that stay together (a box and the corrections of its note). `skip`, `but`: names of entries and kinds of tasks the caller lists itself."""
    hit = lambda text: bool(rx.search(redness.without(text.replace("\u2019", "'"))))      # noqa: E731
    rows = [_row(e.on, e.title, e.text, e.eye) for e in entries if not e.title.startswith((*skip, "Phone call", "Reason of a booking", "Order", "Referral")) and hit(e.text)]
    rows += [r for r in _calls(chart, today, entries, pages)[1] if hit(r["text"])]
    rows += [_task(t, _NAMED.get(t["kind"], "Task")) for t in chart["tasks"] if t["kind"] in (*_NAMED, "clinical", "follow-up", "call") and t["kind"] not in but and hit(f"{t['title']}. {t.get('resolution') or ''}")]
    rows += [_row(look_up._day(a["starts_at"]), "Appointment", a["reason"]) for a in chart["appointments"] if a.get("reason") and hit(a["reason"]) and not (a["status"] in ("cancelled", "no-show", "left") or a["status"] == "scheduled" and look_up._day(a["starts_at"]) >= today)]
    rows += [r for r in _unsigned(chart, today) if hit(r["text"])]
    return [[r] for r in rows] + _blocks(pages, lambda e: e.title != "Code of the visit" and hit(e.text) or also(e))


def _unsigned(chart, today) -> list[dict]:
    return [_row(v["date_of_service"], "Reason of today's visit" if v["date_of_service"] == today else "Reason of a visit that is not signed yet", v["chief_complaint"]) for v in chart["encounters"] if v["status"] in ("queued", "in-progress") and v.get("chief_complaint")]


def _merged(blocks) -> list[dict]:
    """By day, the newest first; what belongs together stays together."""
    return [r for b in sorted((b for b in blocks if b), key=lambda b: (b[0]["on"] or "9999", b[0]["title"], b[0]["text"]), reverse=True) for r in b]


_KIND_OF_OP = re.compile(r"\b(?:cataract|glaucoma|retinal?|corneal?|lid|phaco)\b", I)


def _treated(chart, today, entries, pages, question=""):
    said = _KIND_OF_OP.search(question)
    done = _of(entries, "Treatment")
    done.sort(key=lambda e: ("inject" in e.text.lower(), not (said and said[0].lower()[:6] in e.text.lower())))      # operations and lasers above the injections, the kind that was asked for first
    days = {(e.on, e.eye) for e in done} | {e.on for e in done}
    rows = [_row(e.on, e.title, f"{e.text} ({_ago(e.on, today)})" if e.on else e.text, e.eye) for e in done]
    rows += _merged(_speaks(_SURGERY, chart, today, entries, pages, ("Treatment",), lambda e: e.title == "Code of the visit" and e.on not in days and bool(_SURGERY.search(e.text))))      # visits from before treatments had a list of their own
    note = [f"All operations, lasers and injections are listed, not only those that are “{said[0].lower()}”."] if said and rows else []
    return ("Operations, lasers and injections on file, then every entry that speaks of one", rows, "Nothing found: no operation, laser or injection is on the list of treatments, and none of the usual words for one (surgery, laser, implant, injection ...) stands in an entry.",
            [*note, "Done elsewhere, it is here only if somebody wrote it down. The day beside a problem is the day of that entry, not of the operation."])


def _reasons(chart, today, entries, pages):
    rows = _merged([[r] for r in _unsigned(chart, today)] + _blocks(pages, lambda e: e.title == "Reason for the visit")) + _calls(chart, today, entries, pages)[1]
    return "Why they came, the newest visit first, then what was said on the phone", rows, "No reason is written down at a visit, and no phone call.", ["What was said during a visit stands in its note, not here."]


def _refills(chart, today, entries, pages):
    blocks = []
    for t in chart["tasks"]:
        if t["kind"] == "rx":
            r = _task(t, "Refill" if t["title"].startswith("Refill") else "For the pharmacy")
            blocks.append([{**r, "text": r["text"] + (f". Later: {t['refill_off']}" if t.get("refill_off") else "")}])      # its own words: one bottle may stand for one eye only
    blocks += [[_row(e.on, e.title, e.text)] for e in _of(entries, "Glasses prescription", "Contact lens prescription")]
    blocks += _speaks(_REFILL, chart, today, entries, pages, ("Glasses", "Contact"), lambda e: e.title in ("Prescribed", "Refill ordered"), ("rx",))
    return "Refills and prescriptions, and every entry that speaks of one, newest first", _merged(blocks), "Nothing found: no refill and no prescription is written down in this record.", ["How many refills are left at the pharmacy, or how much is left in the bottle, is not in this record."]


def _billed(chart, today, entries, pages):
    return "Codes of the signed visits", _boxes(pages, lambda e: e.title in ("Code of the visit", "Diagnosis")), "No code is on file at a signed visit here.", ["These are the codes the physician signed. The claim may have been changed since: it stands in the full chart, with what was paid."]


def _letters(chart, today, entries, pages):
    rows = _newest([_task(t, "Letter") for t in chart["tasks"] if t["kind"] == "letter"]) + _merged(_speaks(_LETTER, chart, today, entries, pages, but=("letter",)))
    return "Letters to other doctors, then every entry that speaks of a letter", rows, "Nothing found: no letter is on the front desk's list for this patient, and no entry speaks of one.", ["The clinic prints and sends letters itself. “Done” means that somebody wrote down that it went."]


def _planned(chart, today, entries, pages):
    """The last plan in its own words, and behind it every row that has come since: which of them answers which line is the doctor's to see."""
    if not pages:
        return "The last plan, then what is on file since that day", [], "No signed visit here, so no plan.", []
    day = pages[0][0]["date_of_service"]
    seen = lambda x: look_up._day(x.get("created_at")) or day      # noqa: E731
    plan = _blocks(pages[:1], lambda e: e.title in ("Plan", "Ordered", "Prescribed", "Refill ordered", "Next visit", "Correction"))
    plan = [r for b in plan for r in b]
    since = [_task(t, _NAMED.get(t["kind"], "Task")) for t in chart["tasks"] if t["kind"] in (*_NAMED, "clinical", "follow-up", "call") and (seen(t) >= day or t["status"] == "open" or (look_up._day(t.get("done_at")) or dt.date.min) >= day)]      # an order that was still open is not made anew when it is ordered again
    for s in chart["imaging"]:      # a report about an earlier day may have come since
        since += [{**_row(e.on, e.title, e.text, e.eye), "text": e.text + ("" if e.on and e.on >= day else f" (stored on {look_up._on(seen(s))})")} for e in look_up._of_chart({**_NOTHING, "imaging": [s], "encounters": chart["encounters"]}, today) if e.on and e.on >= day or s.get("created_at") and seen(s) >= day]
    since += [_row(e.on, e.title, e.text, e.eye) for e in entries if e.on and e.on >= day and not e.title.startswith(("Order", "Referral", "Booked", "Return visit", "Medication list, not", "Problem list, over", *look_up.KINDS.values()))]
    since += [_row(e.until, "Medication, came off the list" if e.title.startswith("Med") else "Problem, came off the list", e.text, e.eye) for e in entries if e.title in ("Medication list, not taken any more", "Problem list, over") and (e.until is None or e.until >= day)]
    ahead = [_row(e.on, e.title, e.text, e.eye) for e in _of(entries, "Return visit, not booked", "Booked visit", newest=False)]
    note = [] if any(r["title"].startswith("Plan") for r in plan) else [f"At the last signed visit, {look_up._on(day)}, the plan box is empty."]
    note += [f"The visit of {look_up._on(v['date_of_service'])} is not signed: its plan is not here." for v in sorted(chart["encounters"], key=lambda v: str(v["date_of_service"])) if v["status"] in ("queued", "in-progress") and day <= v["date_of_service"] < today]
    note += [f"What became of the booking of {look_up._on(d)} is not written down." for d in sorted(look_up._day(a["starts_at"]) for a in chart["appointments"] if a["status"] == "scheduled") if day <= d < today]
    return f"The plan of {look_up._on(day)}, then what is on file since that day, newest first", plan + _newest(since) + ahead, None, [*note, "Whether a line of the plan was done is not worked out here. What was done elsewhere is here only if somebody wrote it down."]


_LENS = re.compile(r"phak|\blentis\b|\blensect|\bCE\b(?! mark)|\b[EI]CCE\b|\bKPE\b|\bRLE\b|\bcortical (?:spok|chang|opac)|\b(?:crystalens|panoptix|symfony|vivity|tecnis|acrysof|envista|restor|eyhance|synergy|SN60\w*|SA60\w*|MA60\w*|ZCB\w*)\b|\bIOLs?\b|\b(?:PC|AC|CE)[- /]?IOL|(?<!contact )\blens(?:es)?\b|\bimplant|\bcataract|\bphaco|\bcapsul|\bPCO\b|\bYAG\b|nuclear scler|\b[NCP]SC?C?\b(?= |[.,;]|$)|\btoric\b|\bmultifocal", I)


_IMPLANT = re.compile(_LENS.pattern + r"|\b(?:ozurdex|iluvien|yutiq|retisert|susvimo|durysta|idose|dextenza|i-?stents?|hydrus|xen|ahmed|baerveldt|molteno|express|ex-?press|preserflo|cypass)\b|\bstents?\b|\bshunts?\b|\bvalves?\b|\btubes?\b|\bpellet|\bbuckle|\bprosthe", I)


def _lens(chart, today, entries, pages, question=""):
    rx = _IMPLANT if "implant" in question.lower() else _LENS
    rows = _merged(_speaks(rx, chart, today, entries, pages, ("Contact lens",), lambda e: e.title == "Lens" or e.title == "Code of the visit" and bool(rx.search(e.text))))
    return "The lens at each signed visit, and every entry that speaks of a lens, a cataract or an implant, newest first", rows, "Nothing found: no lens was described at a signed visit, and no entry speaks of a cataract, a lens or an implant.", []


_DISC = re.compile(r"\boptic\b|\bpapill|\bneurit|\bN?A?AION\b|\bLHON\b|\bONHD?\b|\bOND\b|(?-i:\bON\b)|\bNVD\b|\bC ?[:-]? ?D ?0?\.\d|\bcd ratio|\bNFLD?\b|\bpallor|\bP?PPA\b|\bperipapill|\bexcavat|\bdrance|\bcups?\b|\bcupp|\bC ?/ ?D(?:\b|(?=\d))|\bCDR\b|\b(?:optic )?nerves?\b(?! palsy)|\bdis[ck]s?\b|\brims?\b|\bnotch|\bRNFL\b", I)


def _disc(chart, today, entries, pages):
    rows = _merged(_speaks(_DISC, chart, today, entries, pages, (), lambda e: e.title == "Optic nerve" or e.title == "Code of the visit" and bool(_DISC.search(e.text))) + [[_row(e.on, e.title, e.text, e.eye)] for e in _of(entries, look_up.KINDS["oct_nerve"]) if not _DISC.search(e.text)])
    return "The optic nerve at each signed visit, and every entry that speaks of it, newest first", rows, "Nothing found: no optic nerve was described at a signed visit, and no entry speaks of one.", ["The rows are not compared with each other."]


# The back of the eye in the words of a note. It only ADDS rows; the boxes of the exam are listed whatever stands in them.
# Two reviewers' telegram style: with a first, shorter list "Vit heme OS, macs flat" and an Eylea injection were "nothing found". Words that also belong to the front of the eye are taken out first (`_IN_FRONT`): "VH 4" is an angle.
class _Behind:
    IN_FRONT = re.compile(r"\b(?:sub-?conj\w*|conj\w*|discs?|disks?|iris|(?:eye)?lids?|corneal?|splinter|cerebral|brain|intracranial|orbital) (?:hemorrhages?|haemorrhages?|hemes?|nev(?:us|i)|neovasc\w*|exudates?)|\bnevus of the (?:lid|conj\w*|iris)|\bvan herick\W*(?:VH\W*)?(?:grade |gr )?\d?\+?|\bVH\W{0,2}(?:grade |gr |deep|[0-4]\b)|\bhot flash\w*"
                          r"|\bperipheral(?:ly)? (?:iridot\w+|iridectom\w+|anterior|cornea\w*|ulcer\w*|neuropath\w+|vascular|artery|edema|vision|infiltrat\w*|synech\w+)|\b(?:splinter|pin)hole", I)
    RX = re.compile(r"\bfund(?:us|i\b|osc)|retinal|retinit|\bretin(?:a|as|o\w+)\b(?!-a)|\bmacul(?!opap)|\bmacs?\b|\bfove|vitr|\bvit\b|\bdrusen|\b(?:posterior|post) (?:pole|segment|uveitis)|\bperipher|vasculitis|\bchor(?:oid|io)|\bnev(?:us|i)\b|\blattice|schisis|\bdetach|polypoid|diabetic eye disease|\battached|\bhorseshoe|\b(?:retinal|giant|flap|u-shaped|operculated) (?:tear|break|hole)|\btear (?:at|supero|infero)|\bbreaks\b|\bbreak (?:at|supero|infero|nasal|temporal)|\bholes?\b"
                    r"|\bh[a]?emorrh|\bhemes?\b|\bDBHs?\b|\bdot[- /]?blot|\broth spot|hyaloid|\bexudat|cotton[- ]?wool|\bmicroan|\bmacroan|\btelangiect|\bcircinate|\bgeographic|\bepiretinal|\bneovasc|\b(?:vein|artery|venous|arterial) occl|\bvenous beading|\bhollenhorst|\bA/?V nicking|\battenuat|\btortuo|\bvessels\b|\bangioid|\bcherry red|\bcentral serous"
                    r"|\bfloaters?\b|\bflash(?:es|ing)?\b|\bphotops|\bcurtain|\bcobweb|\bwavy|\bdistort|\bmetamorph|\bamsler|\bcentral scotoma|toxoplasm|\bhistoplasm|\bPOHS\b|\bbirdshot|\bpucker|\bcellophane|\bpseudohole|\bstaphyloma|\bmyopic degen|\bdisciform|\bstargardt|vitelliform|\bbest(?:'s)? disease|\b(?:pattern|cone|rod|macular) dystroph|\bbear track|\bmelanoma|\bcobblestone|\bpaving ?stone|\bwhite with(?:out| ?/o) pressure"
                    r"|\bbuckle|\bpan ?retinal|\blaser scars?|\b(?:focal|grid) laser|\bbarri(?:er|cade)|\bcryopexy|\bsilicone oil|\bC3F8|\bSF6\b|\bweiss|\bsyneresis|\basteroid|\bsnow(?:ball|bank|flake)|\bpars plan|\b(?:intermediate|pan) ?uveitis|\bC/?R scar|\bmembrane peel|\bdilated (?:exam|view|fundus)|\bophthalmoscop|\bred reflex|\bB[- ]?scan|\bplaquenil tox|\bbull'?s[- ]eye|\bflat (?:x ?)?360"
                    r"|\bpigment\w* (?:mottl|clump|chang)|\bbone spicul|\btoxo\b|\bhisto spots|\b(?:HCQ|hydroxychloroquine|retinal|no) toxicity|\b(?:no|poor|hazy|limited) view|\bautofluor|\boptos\b|\bBIO\b|\b(?:78|90) ?D\b|\bcommotio|\bberlin|\bsheathing|\bgas bubble|\bembol(?:i|us)\b|\blacquer|\bfuchs'? spot|\bRT O[DSU]\b|\bARMD\b|\bW/O pressure|\birvine|\bmyopic mac|\b(?:pathologic|degenerative) myopia|\bnew spots|\bcommotio"
                    r"|\beylea|aflibercept|\banti-?vegf|\bavastin|\bbevacizumab|\blucentis|\branibizumab|\bvabysmo|\bfaricimab|\bozurdex|\biluvien|\bsyfovre|\bizervay|\bAREDS"
                    r"|\b(?:DFE|PVD|RRD|TRD|HST|N?A?R?AMD|[NW]?V?AMD|DME|CSME|CNVM?|SRNVM?|ERM|VMT|VMA|FTMH|[NP]?PDR|BDR|[CBH]RVO|[CB]RAO|CSCR?|CSR|CHRPE|PCV|IPCV|RVO|RAO|PVR|SBP|LMH|SRF|IRF|SRH|PRP|PPV|RPE|CWS|IRMA|NVE|NVD|ROP|MacTel|WW(?:OP|P)|M/?V/?P|IV[IT]|FAF|IVFA|ICG|ILM|PDT|CMV|ARN)\b|(?-i:\b(?:RD|MH|GA|PED|VH|CME|RP|WWP)\b|\bCoats\b|\bDR\b(?!\.| [A-Z]{2}))", I)

    @classmethod
    def search(cls, text: str):
        return cls.RX.search(cls.IN_FRONT.sub(" ", text))


_BEHIND = _Behind


def _back(chart, today, entries, pages):
    boxes = ("Vitreous", "Macula", "Vessels", "Periphery")
    rows = _merged(_speaks(_BEHIND, chart, today, entries, pages, (), lambda e: e.title in boxes or e.title == "Code of the visit" and bool(_BEHIND.search(e.text)))
                   + [[_row(e.on, e.title, e.text, e.eye)] for e in _of(entries, look_up.KINDS["oct_macula"], look_up.KINDS["fundus_photo"]) if not _BEHIND.search(e.text)])
    return ("Vitreous, macula, vessels and periphery at each signed visit, and every entry that speaks of the back of the eye, newest first", rows,
            "Nothing found: nothing is written for the vitreous, macula, vessels or periphery at a signed visit, and no entry holds the usual words for the back of the eye (retina, macula, vitreous, drusen, bleeding, tear, floaters and the like). A rare word would not be noticed.", ["The optic nerve is not in this list. The rows are not compared with each other."])


_PUPIL = re.compile(r"\bpupil(?!lary dist)|\bR?APD\b|\bA\.P\.D|\bafferent|\befferent|\bmarcus[- ]gunn|\bMG ?(?:pupil|\+|neg|pos)|\bswinging (?:flash)?light|\baniso(?:cor|\b)|\bP\.?E+\.?A?R\.?R?\.?L|\bE*RRL\b|\bPRRL\b|\bmio(?:sis|tic)|\bmydria|\b(?:fixed|mid)[- ]*(?:and |, )?dilated|\bhorner|\badie|light[- ]near|\bparinaud|\bhippus|\bposterior synechia|\b(?:third|3rd|III|oculomotor)(?: (?:cranial )?nerve)? palsy|\b(?:third|3rd|oculomotor) (?:cranial )?nerve|\bCN ?(?:III|3)\b"
                    r"|\bargyll|\bcorectopia|\bpolycoria|\bsphincter|\bcoloboma|\bleu[ck]ocoria|\bIFIS\b|\bfloppy iris|\b(?:round|equal|equally) (?:and )?react|\breactive to light|\bpoor(?:ly)? dilat|\bpeaked|\bbrisk|\bsluggish", I)


def _pupils(chart, today, entries, pages):
    rows = _merged(_speaks(_PUPIL, chart, today, entries, pages, (), lambda e: e.title == "Pupils" or e.title == "Code of the visit" and bool(_PUPIL.search(e.text))))
    return "The pupils at each signed visit, and every entry that speaks of them, newest first", rows, "No pupils are written at a signed visit here, and no other entry holds the usual words for them (pupil, APD, PERRL, anisocoria and the like).", []


_KEEPING = re.compile(r"\b(?:non-?)?(?:complian|adheren)|\b(?:miss|skip|forg[eo]t)\w*|(?:\bnot|n't|\b(?:did|does|do|has|have|is)nt|\bnever) (?:been |really |always |even )?(?:tak|us(?:e|ing)|put|instill|refill|fill|pick|keep|kept|come|came|show|start|buy|bought|get\b|got\b)\w*|\b(?:stopped|quit|stops|quits) (?!on )|\b(?:ran|run|running|runs) (?:out|low)|\bout of (?!town|the |state|pocket|focus|work|range|proportion)"
                       r"|\boff (?:of )?(?:all |her |his |the |their |glaucoma |eye )*(?:drops?|gtts?|meds|medic\w+|treatment)|\bno (?:drops?|gtts?|meds) (?:for|since|x)|\bon (?:her|his|their) own|\b(?:her|him|them)sel(?:f|ves)\b|\bself[- ]?d|\brefus|\bdeclin|\birregular|\brarely|\binconsist|\bintermitt|\bsporadic|\bPRN\b|\bno[- ]?shows?|\bNCNS\b|\bDNKA?\b|\boverdue|lost to follow|\bafford|\bexpensive|\bcosts?\b"
                       r"|\b(?:trouble|difficulty|hard|unable|cannot|can't) .{0,25}(?:drops?|instill|bottle|squeez)|\binstill|\bremind|\bpill ?box|\bonly (?:once|sometimes|when)|\bsometimes\b|\breliab|\bas (?:prescribed|directed)\b", I)


def _keeping(chart, today, entries, pages):
    mine = ("Missed appointment (no-show)", "Cancelled appointment", "Left without being seen")
    late = [e for e in _of(entries, "Return visit, not booked") if e.on and e.on < today]
    rows = _merged([[_row(e.on, e.title, e.text)] for e in [*_of(entries, *mine), *late]] + _speaks(_KEEPING, chart, today, entries, pages, (*mine, "Return visit")))
    over = sorted(look_up._day(a["starts_at"]) for a in chart["appointments"] if a["status"] == "scheduled" and look_up._day(a["starts_at"]) < today)
    return ("Missed and cancelled appointments, and every entry that speaks of missed drops or of keeping to the treatment", rows, "Nothing found: no missed or cancelled appointment, no return visit that is past its day, and none of the usual words (missed, forgot, ran out, compliant ...) stands in an entry.",
            [*[f"What became of the booking of {look_up._on(d)} is not written down." for d in over], "What was not told to the clinic is not in this record."])


def _stopped(chart, today, entries, pages):
    gone, now = _of(entries, "Medication list, not taken any more"), [m for m in chart["medications"] if m["status"] == "active" and not m.get("mistake")]
    def again(e):
        """The same drug on the list in another line: what came off is not gone."""
        name = e.text.split(". On the list since")[0]
        held = cds.read(name).ingredients
        still = sorted({m["name"] for m in now if held & cds.read(m["name"]).ingredients or m["name"].lower() == name.split(",")[0].lower()})
        return f" (on the list now: {', '.join(still)})" if still else ""
    gone.sort(key=lambda e: (e.eye not in look_up.EYES, -(e.until or e.on).toordinal(), e.text))      # what was entered for an eye first
    wrong = sum(1 for m in chart["medications"] if m.get("mistake"))
    allergic = ["On the allergy list: " + ", ".join(story.allergies(chart)) + "."] if chart["allergies"] else []
    note = [f"{wrong} line{'s' if wrong > 1 else ''} taken off as a mistake {'are' if wrong > 1 else 'is'} not shown."] if wrong else []
    return "Came off the medication list, with the reason written then", [_row(e.until or e.on, "Medication", e.text + again(e), e.eye) for e in gone], "No line ever came off the medication list here.", [*allergic, *note, "What was tried elsewhere is here only if somebody wrote it down."]


def _glasses(chart, today, entries, pages):
    rows = _merged([[_row(e.on, e.title, e.text)] for e in _of(entries, "Glasses prescription", "Contact lens prescription")] + _blocks(pages, lambda e: e.title == "Glasses measurement"))
    return "Glasses and contact lenses", rows, "No prescription and no measurement for glasses in the signed visits here.", []


_DILATED = re.compile(r"\bdilat\w*|\bD\.?F\.?E\b", I)


def _dilated(chart, today, entries, pages):
    rows = _boxes(pages, lambda e: e.title in ("Vitreous", "Periphery") or bool(_DILATED.search(e.text)))
    return "Signed visits with something written for the vitreous or the periphery, or about dilating", rows, "No signed visit here has anything written for the vitreous or the periphery, and none speaks of dilating.", ["Whether drops were given then is not looked at."]


# Everything that may speak of the angle or of dilating. It only ADDS rows, so it is wide on purpose: a row too many costs a glance, a missed one a closed angle.
_ANGLE = re.compile(rf"{urgent._NARROW.pattern}|\bgonio|\bangles?\b|\bangular|iridotom|iridectom|\bL?P\.?I\b|\bVH\b|van herick|shaffer|spaeth|schaffer|synechia|\bPAS\b|plateau|phacomorph|nanophthalm|crowded|shallow|occlud|\bclosed (?:for )?\d|\b(?:TM|CBB|trabecular meshwork|ciliary body)\b"
                    rf"|acute (?:attack|glaucoma)|dilat|\bDFE\b|mydria|cyclopleg|tropic|phenyleph|cyclopent|cyclog|mydfrin|syneph|atropin|homatrop|scopolam", I)
_POAG = re.compile(r"\b(?:primary )?open[- ]angle(?: glaucoma)?(?: suspect)?", I)      # the name of a disease, and no word about how the angle looks

_EXAM = re.compile(r"\b(?:yearly |annual )?dilated (?:(?:eye|fundus|retinal) )?exam\w*", I)      # what a booking is for, and nothing about her eyes


def _drops(chart, today, entries, pages):
    seen = lambda text: bool(_ANGLE.search(_POAG.sub(" ", text)))      # noqa: E731
    plan = lambda e: _EXAM.sub(" ", e.text) if e.title.startswith(("Return visit", "Booked", "Missed", "Cancelled", "Left")) else e.text      # noqa: E731
    mine = [e for e in entries if seen(plan(e)) or e.title == "Allergy" and urgent._DROPS.search(e.text) or e.title.startswith("Problem list") and any(f"({c}" in e.text for c in urgent._NARROW_CODES)]
    first = {"Allergy": 0, "Problem list": 1, "Treatment": 2}
    rows = [_row(e.on, e.title, e.text, e.eye) for e in sorted(mine, key=lambda e: (first.get(e.title, 3), -(e.on or dt.date.min).toordinal(), e.title, e.text, e.eye or ""))]
    rows += [_row(None, "Open order or referral", text) for text in story.open_tasks(chart, today, ("order", "referral")) if seen(text)]
    rows += _boxes(pages, lambda e: e.title == "Anterior chamber" or e.title not in ("Code of the visit", "Eye movements", "Lids") and seen(e.text))
    return ("Angles, dilating, and allergies to the drops", rows, "Nothing found: no narrow angle on the problem list, no dilating drop on the allergy list, no anterior chamber described at a signed visit, and no entry that speaks of the angle or of dilating.",
            ["This is what is written here. It does not say that dilating is safe."])


def _scan(kind):
    def rows_of(chart, today, entries, pages):
        names = [look_up.KINDS[k] for k in look_up.KINDS if k == kind or kind == "oct" and k.startswith("oct_")]
        rows = [_row(e.on, e.title, e.text, e.eye) for e in _of(entries, *names)]
        none = f"No {_NAMES[kind] if kind.startswith('oct') else _NAMES[kind].lower()} is stored in this record."
        notes, title = ["Pictures taken elsewhere are here only if somebody filed them."], f"{_NAMES[kind]}, stored here"
        if kind != "outside_report":      # done elsewhere, it may stand in a report or in what became of an order
            word = re.compile(rf"\b{_SCAN[kind]}\b", I)
            said = [_row(e.on, e.title, e.text, e.eye) for e in _of(entries, "Outside report") if word.search(e.text)]
            said += [_task(t, "Order" if t["kind"] == "order" else "Referral") for t in chart["tasks"] if t["kind"] in ("order", "referral") and word.search(f"{t['title']}. {t.get('resolution') or ''}")]
            if said:
                title += ", then the orders and reports that name it"
                notes = ([] if rows else [none]) + notes
            rows += _newest(said)
        return title, rows, none, notes
    return rows_of


_ASK = {"ahead": _ahead, "calls": _calls, "orders": _orders, "stopped": _stopped, "glasses": _glasses, "dilated": _dilated, "drops": _drops, "treated": _treated, "reasons": _reasons, "refills": _refills, "billed": _billed, "letters": _letters, "planned": _planned, "lens": _lens, "disc": _disc, "back": _back, "pupils": _pupils, "keeping": _keeping, **{f"scan:{k}": _scan(k) for k in _SCAN}}


_BOXES = {"back": ("Vitreous", "Macula", "Vessels", "Periphery"), "pupils": ("Pupils",), "disc": ("Optic nerve",), "lens": ("Lens",)}      # how an exam of this kind begins its lines
_LIMIT = re.compile(r"\b(?:(?:at |since )?(?:the )?last (?:visit|time)|this year|recently|lately)\b(?! (?:she|he|they|we|you|i)\b)", I)
_ALSO = re.compile(r"\b(?:last year|last month|last week|in (?:19|20)\d\d|in (?:january|february|march|april|may|june|july|august|september|october|november|december)(?: (?:19|20)\d\d)?|(?:in |on |of |for )?(?:the |her |his |their )?(?:right|left) eye|(?:since|over the|within the) .+)$", I)


def _last_of(question: str, entries) -> list[dict]:
    """"When is she due for a visual field?": the last one that is stored here, beside what is ahead."""
    kind = next((k for k, w in _SCAN.items() if k != "outside_report" and re.search(rf"\b{w}\b", question, I)), None)
    if not kind:
        return []
    got = _of(entries, *(look_up.KINDS[k] for k in look_up.KINDS if k == kind or kind == "oct" and k.startswith("oct_")))
    name = _NAMES[kind] if kind.startswith("oct") else _NAMES[kind].lower()
    return [_row(e.on, f"The last {name} stored here", e.text, e.eye) for e in got if e.on == got[0].on] or [_row(None, f"The last {name}", "none is stored here")]


def answer(question: str, chart: dict, today: dt.date) -> dict | None:
    """None = another question. {"key", "title", "rows": [{"on", "title", "text"}], "more", "none": said when there is no row of that kind, "notes"}"""
    key = understand(question)
    if not key:
        return None
    entries = look_up._of_chart(chart, today)
    pages = _pages(chart)
    title, rows, none, notes, *orders = _ASK[key](chart, today, entries, pages, *([question] if key in ("treated", "orders", "lens") else []))
    if key == "ahead":      # the orders last: 30 of them must not push out why nothing is booked
        rows = rows + _last_of(question, entries) + orders[0]
    elif rows and key != "planned" and (m := _LIMIT.search(question) or key != "treated" and _ALSO.search(story._plain(question))):
        notes = [f"All of them are listed, not only those of “{m[0]}”.", *notes]
        last = pages[0][0]["date_of_service"] if pages else None
        if last and key in ("reasons", "refills", "billed") and not any(r["on"] == str(last) for r in rows):      # else the visit before it is taken for the last one
            notes = [f"At the last signed visit, {look_up._on(last)}, nothing of this kind is written.", *notes]
        if last and key in _BOXES and not any(r["on"] == str(last) and r["title"].startswith(_BOXES[key]) for r in rows):
            notes = [f"At the last signed visit, {look_up._on(last)}, these boxes of the exam are empty: {', '.join(_BOXES[key]).lower()}.", *notes]
    return {"key": key.split(":")[0], "title": title, "rows": rows[:MOST], "more": max(0, len(rows) - MOST), "none": none if key == "ahead" or not rows else None, "notes": notes}


def at_hand(chart: dict) -> dict:
    """What stands on the lists now, whole: for a question whose words are nowhere in the record."""
    side = lambda x: f" ({look_up.EYES[x['eye']]})" if x.get("eye") in look_up.EYES and look_up.EYES[x["eye"]] not in x.get("description", x.get("name", "")).lower() else ""      # noqa: E731
    return {"problems": sorted(f"{p['description']}{side(p)}" for p in chart["problems"] if p["status"] == "active"),
            "medicines": sorted(f"{m['name']}{', ' + m['sig'] if m['sig'] else ''}{side(m)}{'. ' + told_meds.used(m) if m.get('use_kind') else ''}" for m in chart["medications"] if m["status"] == "active" and not m.get("mistake")),
            "allergies": story.allergies(chart)}
