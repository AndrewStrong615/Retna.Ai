"""Everyday questions about a KIND of entry: "When is her next appointment?", "Did she call?", "Has she ever had an OCT?", "Can I dilate her?" (the visit assistant; app/look_up.py calls it).

Before, such a question looked for its words, and "No entry holds the word appointment" is no answer. Here every row of that kind is listed by its day, and an empty list says what was counted
("no booking ahead, no return visit due and no open order here"), never what it means for the patient. Whole known wordings only. Pure: the public demo runs this same code.
Also `at_hand`: when nothing in the record holds the words of a question, the problem, medication and allergy lists stand there whole, so that the doctor can see at once what is on them.
"""
import datetime as dt
import re

from . import cds, look_up, story, urgent

I = re.I      # noqa: E741
_SHE, _HER, _ONE = r"(?:she|he|they|the patient|this patient)", r"(?:her|him|them|the patient|this patient)", r"(?:she|he|the patient|this patient)"
_THE = r"(?:(?:the|her|his|their|any|an|a|all|all the|all her|all his) )?"
_EVER = rf"(?:(?:has|have|does|do) {_SHE} (?:ever |already |yet )?(?:had|gotten|got|have)|did {_SHE} (?:ever )?(?:have|get)|(?:have|did) we (?:ever )?(?:done|do|have)|(?:is|are) there|do (?:we|you) have|how many|(?:show|list)(?: me)?|when did {_SHE} (?:last )?(?:have|get)|when did we (?:last )?do)"
_WHEN = r"(?:when (?:is|was|are)|what (?:is|was|are))"
_VISIT = r"(?:appointments?|visits?|follow[- ]?ups?(?: visits?| appointments?)?|return visits?|bookings?)"
_SCAN = {"oct_macula": r"(?:macular? octs?|octs? (?:of the |of her |of his )?macula)", "oct_nerve": r"(?:(?:optic )?nerve octs?|octs? (?:of the |of her |of his )?(?:optic )?nerve|rnfl(?: octs?)?)", "oct": r"(?:octs?(?: scans?)?)",
         "visual_field": r"(?:(?:visual )?fields?(?: tests?)?|hvfs?|perimetry)", "fundus_photo": r"(?:(?:fundus |retinal? )?(?:photos?|pictures?|photographs?))", "outside_report": r"(?:outside reports?|reports? from outside)"}
_TEST = "|".join(_SCAN.values())
_BACK = r"(?:back|again|in)"
FORMS = [(k, re.compile(w, I)) for k, w in [
    ("ahead", rf"{_WHEN} {_THE}(?:next|upcoming|future|coming) {_VISIT}|{_THE}(?:next|upcoming|future|coming) {_VISIT}|when (?:is|are) {_SHE} (?:coming|due|scheduled|booked)(?: to (?:come|be seen))?(?: {_BACK})?(?: next)?|when (?:should|does|do|will|must) {_SHE} (?:need to )?(?:come|return|be seen|follow up)(?: {_BACK})?(?: next)?|"
              rf"(?:is|are) {_SHE} (?:booked|scheduled)(?: (?:for )?(?:anything|{_THE}{_VISIT}|again|to come back))?|(?:does|do|has|have) {_SHE} (?:have|got|an?) ?{_THE}(?:next |upcoming |future )?(?:{_VISIT}|visit booked|appointment booked)(?: (?:booked|scheduled|ahead|coming up|coming))?|(?:is|are) there {_THE}(?:next |upcoming |future ){_VISIT}|"
              rf"when (?:should|do|will|must) (?:i|we) see {_HER} (?:again|back|next)|when (?:is|are) {_SHE} (?:next )?due (?:for|to have) {_THE}(?:next )?(?:{_TEST}|dilated exam|dilation|exam|eye exam|check ?up|injections?|follow[- ]?up)|(?:is|are) {_SHE} (?:over)?due (?:for|to have) {_THE}(?:next )?(?:{_TEST}|dilated exam|dilation|exam|eye exam|check ?up|injections?|follow[- ]?up)|{_WHEN} {_THE}(?:next|return) (?:{_TEST}|dilated exam|injections?)(?: due)?"),
    ("calls", rf"(?:did|has|have) {_SHE} (?:ever )?call(?:ed)?(?: (?:us|in|the office|the clinic|recently|lately|since(?: the)?(?: last)? visit))?|(?:(?:are|were) there )?(?:any |the |her |his |all |show |list )*(?:phone |telephone |patient )?calls(?: (?:from {_HER}|on file|lately|recently))?|(?:(?:has|have) there been )?any (?:phone )?calls|when did {_SHE} (?:last )?call|what did {_SHE} (?:call about|say on the phone)|why did {_SHE} call|{_THE}(?:last|recent|latest) (?:phone )?calls?"),
    ("orders", rf"(?:what|which)? ?(?:did|have) (?:we|i) (?:ever )?(?:order(?:ed)?|refer(?:red)? {_HER})(?: anything| something| any tests?)?(?: (?:for {_HER}|last time|(?:at )?(?:the )?last visit|the last time))?|what (?:was|has been|were) ordered(?: last time| last visit| at the last visit)?|(?:what|which) (?:tests|orders|referrals|labs) (?:were|have been|did we|have we|did i|have i) ?(?:ordered|order|sent|send|made|make)?(?: last time| last visit)?|"
               rf"(?:(?:show|list)(?: me)? )?{_THE}(?:orders|referrals|orders and referrals|lab orders|tests ordered)(?: on file)?|(?:are|is|did) {_THE}(?:lab|test|blood|culture|biopsy|blood test|imaging|mri|ct) ?(?:results?|work|tests?|reports?|scans?)? (?:back|in|here|come back|come in|ready)(?: yet)?|(?:are|is|have|did) {_THE}(?:labs|results|cultures) (?:back|in|here|come back|come in|ready)(?: yet)?|{_THE}(?:lab|test|blood) results|did {_THE}(?:results?|labs?) come (?:back|in)|(?:any )?(?:results?|labs?) back(?: yet)?|"
               rf"(?:was|has|were|is|have) {_SHE} (?:ever )?(?:been )?referred(?: (?:to )?(?:anyone|anybody|someone|somebody|elsewhere|out))?|what did (?:the |her |his )?(?:(?:retina|retinal|cornea|corneal|glaucoma|oculoplastics?|plastics|neuro(?:logy|-ophthalmology)?|other|outside|referral) ?)?(?:specialist|surgeon|consultant)(?:'s| s)? (?:say|write|find|report|recommend|do|report say|letter say)|(?:is|are|do we have) there {_THE}(?:letters?|reports?|notes?|answers?) (?:back )?from (?:the |her |his |another )?(?:specialist|surgeon|pcp|primary care(?: doctor| physician)?|retina(?:l)?(?: specialist| doctor)?|other doctors?)"),
    ("stopped", rf"(?:what|which) (?:eye )?(?:drops?|medications?|medicines?|meds|drugs) (?:has {_ONE} |have they |did {_ONE} )(?:already )?(?:failed?|stop(?:ped)?|come off|came off|not tolerated?|quit)|(?:what|which) (?:eye )?(?:drops?|medications?|medicines?|meds|drugs) (?:were|was|have been|did (?:we|i)|have (?:we|i)) (?:stop(?:ped)?|discontinue[d]?|tak(?:e|en) off)|"
                rf"what (?:has {_ONE}|did {_ONE}) (?:failed?|not tolerate[d]?)|(?:(?:show|list)(?: me)? )?{_THE}(?:stopped|discontinued|failed|past|previous|old|former) (?:eye )?(?:drops|medications|medicines|meds|drugs)|(?:any|which|what) (?:eye )?(?:drops?|medications?|medicines?|meds|drugs) (?:that )?{_ONE} (?:could not|couldn't|can not|cannot|can't|did not|didn't) tolerate|has {_ONE} failed (?:any )?(?:drops?|medications?|treatments?|anything)"),      # "which pressure drops": may_have.py knows that kind
    ("glasses", rf"(?:what(?: is|'s| was| are)? )?{_THE}(?:last |current |latest |most recent |old )?(?:glasses|spectacles?|eyeglass(?:es)?|contact lens|contacts?|glasses or contact lens) ?(?:prescriptions?|rx|numbers|power|measurements?)|(?:what(?: is|'s| was)? )?{_THE}(?:last |current |latest |previous |most recent )?(?:refractions?|manifest(?: refraction)?|mrx)|(?:did|has|have) {_THE}(?:(?:glasses|spectacle|eyeglass) (?:prescriptions?|rx)|refractions?|glasses) changed?|"
                rf"when did {_SHE} (?:last )?(?:get|have) {_THE}(?:new |last )?(?:glasses|glasses prescription|refraction)|when (?:was|were) {_THE}(?:last )?(?:glasses(?: prescription)?|refraction) ?(?:written|prescribed|made|done|changed)?|(?:does|do) {_SHE} (?:have|wear) (?:glasses|contacts?|contact lenses|a glasses prescription)"),
    ("dilated", rf"(?:was|were|has|have|did) {_SHE} (?:ever )?(?:been |get )?dilated?(?: (?:last time|(?:at )?(?:the )?last visit|the last time|before|here|this year))?|when (?:was|were) {_SHE} (?:last )?dilated(?: last)?|when (?:was|is) {_THE}(?:last |latest )?(?:dilated (?:exam|fundus exam|eye exam|retinal exam)|dilation|dfe)|{_THE}last (?:dilated (?:exam|fundus exam|eye exam)|dilation|dfe)|when did (?:i|we) (?:last )?dilate {_HER}(?: last)?"),
    ("drops", rf"(?:can|may|should|could) (?:i|we|you|{_SHE}) (?:be )?dilated?(?: {_HER})?(?: today| now)?|(?:is it |is it ok |is it okay |ok |okay |safe )+to dilate(?: {_HER})?(?: today| now)?|(?:any |is there (?:any|a) )(?:reason|problem|risk)s? (?:not to|with|against|in) dilat(?:e|ing|ion)(?: {_HER})?|(?:does|do) {_SHE} have (?:a )?narrow angles?|narrow angles?|are {_THE}angles? (?:narrow|open)|is {_THE}angle (?:narrow|open)|(?:can|may) (?:i|we) give {_HER} (?:the )?dilating drops"),
]]
_NOTHING = {k: [] for k in ("medications", "problems", "allergies", "treatments", "imaging", "calls", "tasks", "appointments", "recalls", "encounters")}
_SCANS = [(k, re.compile(rf"(?:{_EVER} |when (?:was|were) )?{_THE}(?:(?:last|latest|previous|earlier|old|prior|other) )?{w}(?: (?:done|taken|here|before|on file|with us|ever|made|yet|last time|(?:has|have|did) {_SHE} (?:had|have)|(?:have|did) we (?:done|do|have)))*", I)) for k, w in _SCAN.items()]
_BARE = re.compile(rf"(?:(?:the|her|his|their|all) )?(?:(?:last|latest|previous|earlier|old|prior|other) )?(?:{_TEST})", I)      # "last OCT", "photos": looked for as before
_NAMES = {**look_up.KINDS, "oct": "OCT"}
MOST = 30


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


def _boxes(pages, want) -> list[dict]:
    """The boxes and corrections `want` takes, one row per visit and eye. Whatever is shown of a corrected note has all its corrections right behind it."""
    out = []
    for v, lines, fixes in pages:
        rows = [_row(v["date_of_service"], e.title, e.text + (" (that note was corrected later)" if fixes else ""), e.eye) for e in lines if want(e)]
        if rows or any(want(look_up.Entry("Correction", f["text"])) for f in fixes):
            out += rows + [_row(f["on"], f"Correction of the note of {look_up._on(v['date_of_service'])}", f["text"]) for f in fixes]
    return out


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


def _orders(chart, today, entries, pages):
    rows = []
    for t in chart["tasks"]:
        if t["kind"] == "clinical" and t["status"] == "open" and t["title"].startswith("Read the "):
            rows.append(_row(look_up._day(t["created_at"]), "Waits to be read", t["title"], None if story._EYES.search(t["title"]) else t.get("eye")))
        if t["kind"] in ("order", "referral"):
            on, off, why = look_up._day(t.get("created_at")), look_up._day(t.get("done_at")), t.get("resolution") or ""
            state = "still open" if t["status"] == "open" else f"{'done' if t['status'] == 'done' else 'not done'}{f' on {look_up._on(off)}' if off else ''}{f': {why}' if why else ''}"
            rows.append(_row(on or off, "Order" if t["kind"] == "order" else "Referral", f"{t['title']}. {state[0].upper()}{state[1:]}", None if story._EYES.search(t["title"]) else t.get("eye")))
    rows += [_row(e.on, e.title, e.text, e.eye) for e in _of(entries, look_up.KINDS["outside_report"])]
    rows.sort(key=lambda r: (r["on"] or "", r["title"], r["text"]), reverse=True)
    return "Orders, referrals and outside reports, newest first", rows, "No order, no referral and no outside report in this record.", []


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
    rows = [_row(e.on, e.title, e.text) for e in _of(entries, "Glasses prescription", "Contact lens prescription")] + _boxes(pages, lambda e: e.title == "Glasses measurement")
    rows.sort(key=lambda r: r["on"] or "", reverse=True)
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
        if kind != "outside_report":      # done elsewhere, it may stand in a report or in what became of an order
            word = re.compile(rf"\b{_SCAN[kind]}\b", I)
            rows += [_row(e.on, e.title, e.text, e.eye) for e in _of(entries, "Outside report", "Order", "Referral") if word.search(e.text)]
        return f"{_NAMES[kind]}, stored here", rows, f"No {_NAMES[kind] if kind.startswith('oct') else _NAMES[kind].lower()} is stored in this record.", ["Pictures taken elsewhere are here only if somebody filed them."]
    return rows_of


_ASK = {"ahead": _ahead, "calls": _calls, "orders": _orders, "stopped": _stopped, "glasses": _glasses, "dilated": _dilated, "drops": _drops, **{f"scan:{k}": _scan(k) for k in _SCAN}}


_LIMIT = re.compile(r"\b(?:(?:at |since )?(?:the )?last (?:visit|time)|this year|recently|lately)\b(?! (?:she|he|they|we|you|i)\b)", I)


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
    title, rows, none, notes, *orders = _ASK[key](chart, today, entries, _pages(chart))
    if key == "ahead":      # the orders last: 30 of them must not push out why nothing is booked
        rows = rows + _last_of(question, entries) + orders[0]
    elif rows and (m := _LIMIT.search(question)):
        notes = [f"All of them are listed, not only those of “{m[0]}”.", *notes]
    most = 300 if key == "drops" else MOST      # an angle must not hide behind "and 5 more"
    return {"key": key.split(":")[0], "title": title, "rows": rows[:most], "more": max(0, len(rows) - most), "none": none if key == "ahead" or not rows else None, "notes": notes}


def at_hand(chart: dict) -> dict:
    """What stands on the lists now, whole: for a question whose words are nowhere in the record."""
    side = lambda x: f" ({look_up.EYES[x['eye']]})" if x.get("eye") in look_up.EYES and look_up.EYES[x["eye"]] not in x.get("description", x.get("name", "")).lower() else ""      # noqa: E731
    return {"problems": sorted(f"{p['description']}{side(p)}" for p in chart["problems"] if p["status"] == "active"),
            "medicines": sorted(f"{m['name']}{', ' + m['sig'] if m['sig'] else ''}{side(m)}" for m in chart["medications"] if m["status"] == "active" and not m.get("mistake")),
            "allergies": story.allergies(chart)}
