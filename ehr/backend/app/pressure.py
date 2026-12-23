"""The target pressure per eye and the highest pressure measured here, for patients with glaucoma. Nothing is stored and nobody fills in a box: the
newest signed words of a physician that name a target ("Target 18 both eyes") stand under today's number with their date.

The number is COMPARED with today's only when nothing can be mistaken, because a wrong or an outdated target is worse than none: `stated` knows every
word of the sentence, and nothing said after it touches it. Two reviewers' ordinary sentences broke every looser rule ("IOP above target at 24", "Target 18,
left eye", "Target 18. Make that 15."). To allow a wording add WORDS to the lists below; never relax that rule. Everything else that speaks of a target is
shown in the physician's own words, beside the last target that was understood, and nothing is compared."""
import re

from . import audit

LOWEST, HIGHEST = 5, 30      # mmHg: a target outside these is something else, or a slip
_WORDS = {w: n for n, w in enumerate("eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split(), 8)}
_NUMBER = re.compile(r"\btwenty[ -](one|two|three|four)\b|\b(" + "|".join(_WORDS) + r")\b")

# ---------- which sentences speak of a target pressure at all ----------
_TARGET = re.compile(r"\b(?:target\w*|tgt)\b")
_GOAL = re.compile(r"\b(?:goals?|aim(?:s|ing)?)\b")                               # only beside a pressure or a number of one
_WANT = re.compile(r"\b(?:want|keep|need|prefer|like|get|bring|maintain|hold)\w*\b.{0,40}\b(?:iops?|pressures?|teens|single digits)\b|\b(?:iops?|pressures?) (?:should|must|needs?|has|ought)\b")
_LOWER = re.compile(r"\b(?:lower|higher|tighter|new|change\w*)\b")
_IOP = re.compile(r"\b(?:iops?|pressures?|teens|single digits|mm ?hg)\b")
_NOT_EYE = r"(?:bp|blood (?:pressure|sugar)|(?:hemoglobin |hb ?)?a1c|glucose|sugar|weight|ldl|cholesterol)"
_OTHER = re.compile(rf"{_NOT_EYE} (?:targets?|goals?)\b[^,;]*|(?:targets?|goals?) (?:for )?{_NOT_EYE}\b[^,;]*|"                                   # "blood pressure goal 130/80"
                    r"(?:aim(?:ing)?(?: for)?|(?:refractive |iol |lens )?target(?: is| of)?)? ?(?:plano|emmetropia|[-+] ?\d\.\d\d?)(?: sphere)?(?: (?:od|os|ou))?")   # of a lens

# ---------- a sentence is a row of parts between commas, and each must be one of these ----------
_EYE = r"(?:od|os|ou)"
_NUM = r"(\d{1,2})(?: ?(?:-|–|to) ?(\d{1,2}))?(?: ?mm ?hg)?(?: (?:or|and) (?:below|less|lower|under))?"
_LINK = r"(?: (?:is|are|of|at|to|remains|stays|now|set at|set to|range|about|around|approximately|~|max|at most|lowered to|reduced to|unchanged at|unchanged|below|under|less than|no (?:higher|more) than|at or below|<=?|≤)){0,3} "
_HEAD = r"(?:(?:the|our|new|same|current|set|set a|keep|continue) )?(?:(?:iop|(?:eye |intraocular )?pressure) )?(?:targets?|tgt|goals?)(?: (?:iops?|(?:eye |intraocular )?pressures?))?"
_IS_IOP = r"(?:(?: is| of)? (?:iop|pressure))?"
_AND = r"(?: ?[,;/&]| and)?(?: and)?(?: target)?"
_E, _E2 = rf"({_EYE})", rf"(?:,? (?:in |for )?({_EYE}))?"
_FORMS = [re.compile(p) for p in (                                                # every group: eye, low, high (in the order said)
    rf"(?P<a>{_HEAD}{_IS_IOP}|aim(?:ing)? for(?: an?)?(?: iop| pressure)?|(?:lower|reduce|change|tighten|raise|set) (?:the )?(?:iop )?target(?: iop| pressure)? to){_LINK}{_NUM}{_E2}",
    rf"(?P<b>{_HEAD}{_IS_IOP}) (?:for )?{_E}{_LINK}{_NUM}",
    rf"(?P<c>{_HEAD}{_IS_IOP}){_LINK}{_NUM} (?:in )?{_E}{_AND}{_LINK}{_NUM} (?:in )?{_E}",
    rf"(?P<d>{_HEAD}{_IS_IOP})(?: is| are)? {_E}{_LINK}{_NUM}{_AND} {_E}{_LINK}{_NUM}",
    rf"(?P<e>){_E} {_HEAD}{_LINK}{_NUM}",
    rf"(?P<f>){_E} {_HEAD}{_LINK}{_NUM}{_AND} {_E}(?: {_HEAD})?{_LINK}{_NUM}",
    rf"(?P<g>iop(?: is)? (?:above|over|below|under|not at)) (?:the )?target of {_NUM}{_E2}",                                                       # "of": else it is the pressure of today
    rf"(?P<h>iop(?: is)? \d{{1,2}}(?: ou)?(?: today)?(?: is)? (?:above|over|below|under)) (?:the )?target(?: of)? {_NUM}{_E2}")]
_DISEASE = set("poag ntg pacg coag ohtn oht xfg pdg primary secondary open angle open-angle angle-closure closure normal tension low-tension ocular hypertension glaucoma pigmentary pseudoexfoliation "
               "pseudoexfoliative exfoliation juvenile chronic mild moderate severe advanced early stage indeterminate stable controlled uncontrolled progressing suspect "
               "od os ou in of with and both iop well".split())
_STATE = set("iop iops pressure pressures is are at on above below near over under well just still slightly not no longer within in the target goal range today both and od os ou "
             "good excellent stable fine great doing off to meets meeting met reached has yet close hitting achieved maintained controlled poag ntg glaucoma drops drop meds "
             "latanoprost bimatoprost travoprost tafluprost timolol dorzolamide brinzolamide brimonidine netarsudil cosopt combigan xalatan lumigan".split())
_ON_DROPS = re.compile(r"\b(?:on|with) (?:\d|one|two|three|four) (?:drops?|meds?|medications?|agents?)\b")
# what is to be done says nothing about the target, as long as none of `_TOUCHES` is in it
_PLAN = re.compile(r"(?:and |then |will |please )?(?:continue|cont|start|add|resume|refill|stop|return|rtc|rto|follow|f/u|fu|see|repeat|recheck|check|order|obtain|schedule|monitor|observe|oct|hvf|vf|visual fields?|"
                   r"gonioscopy|pachymetry|photos?|next visit|back in|no change in (?:drops|treatment|therapy|medications?)|same (?:drops|treatment)|call (?:if|with)|slt|refer|tears|artificial tears|use|take)\b")
_TOUCHES = re.compile(rf"\b(?:target\w*|tgt|goals?|aim\w*|iops?|pressures?|teens|digits|low(?:er)?|high(?:er)?|tight\w*|relax\w*|revis\w*|adjust\w*|reduc\w*|rais\w*|instead|rather|actually|sorry|oops|mistake|"
                      rf"correction|disregard|cancel\w*|ignore|wrong|scratch|but|however|although|though|except|unless|until|mean|meant|same|other|better|worse|it|that|this|them|those|{_EYE} \d+|\d+ {_EYE})\b(?!-)|"
                      r"\bno,|\?|\bnot? \d")
_TIMES = re.compile(r"\b\d+(?:[-–]\d+)?(?:\.\d+)? ?(?:%|mg|x|times?|days?|d|weeks?|wks?|w|months?|mos?|m|years?|yrs?|y|drops?|gtts?|meds)(?!\w)|\b\d*\.\d+\b|\b(?:24|30|10)-2\b|\b20/\d+")
_IOP_READ = re.compile(rf"(?:iops?|pressures?)?(?: is| was| today)?(?:(?: ?{_EYE})? ?\d{{1,2}}(?: ?{_EYE})?(?: ?(?:and|/) ?(?={_EYE}|\d))?){{1,2}}(?: today)?")

GLAUCOMA = re.compile(r"glaucoma|\bocular hypertension\b|\b(?:poag|ntg|pacg|ohtn|oht|xfg|pdg)\b", re.I)
_SENTENCES = re.compile(r"(?<!\bDr\.)(?<!\bvs\.)(?<=[.!?;])\s+(?=\S)|\n+")


def _plain(s):
    """The sentence in one spelling: small letters, digits, eyes as od / os / ou, no colons."""
    s = " " + re.sub(r"[:=]", " ", s.lower()) + " "
    s = _NUMBER.sub(lambda m: str(21 + "one two three four".split().index(m[1])) if m[1] else str(_WORDS[m[2]]), s)
    for eye, said in (("ou", r"o\.u\.|both eyes|each eye|bilateral(?:ly)?|(?:the )?(?:right and left|left and right)(?: eyes?)?|(?:od|o\.d\.) and (?:os|o\.s\.)|\bboth\b(?= *[,.;]| *$| \d)"),
                      ("od", r"o\.d\.|(?:the )?right eye|right(?! now| away| after| before)"), ("os", r"o\.s\.|(?:the )?left eye|left(?! without| before| after| the| with)")):
        s = re.sub(rf"(?<!\w)(?:{said})(?!\w)", eye, s)
    s = re.sub(r"([<≤~])(?=\d)", r"\1 ", re.sub(r"\s+", " ", s))
    return re.sub(r"(?<= o[dsu]) (?=(?:continue|cont|rtc|return|start|add|recheck)\b)", ", ", s).strip(" .!;,•*")


def _mentions(s):
    return bool(_TARGET.search(s) or _WANT.search(s) or _GOAL.search(s) and (_IOP.search(s) or _LOWER.search(s) or re.search(r"\b(?:[5-9]|[12]\d)\b", _TIMES.sub(" ", s))))


def _only(words, part):
    return bool(part) and all(w in words for w in part.split())


def _harmless(part):
    return bool(_PLAN.match(part)) and not _TOUCHES.search(re.sub(r"\bto (?:reach|meet|achieve|get to) (?:the )?target(?: iop| pressure)?$", "", part))


def _state(part):
    part = _ON_DROPS.sub("on drops", part)
    return bool(re.search(r"\b(?:targets?|goals?)\b", part)) and re.search(r"\b(?:at|on|above|below|near|over|under|within|in|off|to|meet\w*|met|reached|achieved|maintained|hitting)\b", part) is not None and _only(_STATE, part)


def _read(sentence):
    """One sentence, already `_plain`: {eye: (mmHg, as said)}; {} = it sets no target pressure; None = it speaks of one, and nobody can be sure."""
    if len(sentence) > 300:
        return None if _mentions(sentence) else {}
    if not _mentions(sentence):
        return {}
    parts = [p.strip() for p in re.split(r"[,;]", sentence) if p.strip()]
    other = [not _IOP.search(p.replace("blood pressure", "")) and bool(_OTHER.fullmatch(p)) for p in parts]
    if all(o or _state(p) or _harmless(p) or _only(_DISEASE, p) or _IOP_READ.fullmatch(p) for o, p in zip(other, parts)) or any(other) and all(o or not _TOUCHES.search(p) for o, p in zip(other, parts)):
        return {}
    first = True
    for i in range(len(parts)):
        rest = ", ".join(parts[i:])
        for form in _FORMS:
            for end in (len(rest), *(m.start() for m in reversed(list(re.finditer(",", rest))))):
                m = form.fullmatch(rest[:end])
                if m and all(_harmless(p.strip()) for p in rest[end:].split(",") if p.strip()):
                    return _values(m, parts[:i])
        # what stands before the target: the disease, the pressures just measured, or what is to be done
        if not (_only(_DISEASE, parts[i]) or _harmless(parts[i]) and not re.search(r"\b(?:if|when|once|after|before|in case)\b", parts[i]) or _IOP_READ.fullmatch(parts[i]) and (parts[i].startswith(("iop", "pressure")) or not first)):
            return None
        first = False
    return None


def _values(m, before):
    said, out = m.groups()[1:], []
    leads = set("bdef") & set(m.groupdict())                                    # forms in which the eye stands before its number
    for k in range(0, len(said), 3):
        eye, low, high = said[k:k + 3] if leads else (said[k + 2], said[k], said[k + 1])
        low, high = int(low), int(high or low)
        if not LOWEST <= low <= high <= HIGHEST:
            return None
        if eye is None:
            named = set(re.findall(rf"\b{_EYE}\b", " ".join(before)))
            if len(named) > 1 or named and not all(_only(_DISEASE, p) for p in before):
                return None                                                     # "Timolol left eye, target 15": the target of which eye?
            eye = named.pop() if named else None
        out.append((eye, high, f"{low}–{high}" if high > low else str(low)))
    if len(out) == 2 and {out[0][0], out[1][0]} != {"od", "os"}:
        return None
    return {e: (mmhg, words) for eye, mmhg, words in out for e in ({"od": ["OD"], "os": ["OS"], "ou": ["OD", "OS"], None: ["OD", "OS", ""]}[eye])}


def stated(text):
    """What the signed words of one note say about the target: (None, None) = nothing; ({eye: {"mmhg", "text", "said"}}, None) = understood for sure;
    (None, words) = a target is spoken of, and these are the words."""
    raw = [s.strip() for s in _SENTENCES.split(text or "") if s.strip()]
    plain = [_plain(s) for s in raw]
    out, about, unsure = {}, [], False
    for i, s in enumerate(plain):
        got = _read(s)
        if got == {}:
            # nothing said after a target may touch it: the next sentence at all, any later one with a correction or with an eye and a number
            if about and s and not _harmless(s) and not _only(_DISEASE, s.replace(",", " ")) and not all(_state(p.strip()) for p in s.split(",")) and (
                    _TOUCHES.search(s) or i == about[-1] + 1 and re.search(r"\d", _TIMES.sub(" ", s))):
                about.append(i)
                unsure = True
            continue
        about.append(i)
        if got is None:
            unsure = True
            continue
        if "" in got:                                                           # no eye was said: both, unless the glaucoma or the sentence before is one eye's
            got.pop("")
            near = [plain[i - 1]] if i else []
            if any(len({"od", "os", "ou"} & set(re.findall(r"\w+", p))) == 1 and not re.search(r"\bou\b", p) for p in near + [p for p in plain if GLAUCOMA.search(p)]):
                unsure = True
        for eye, (mmhg, words) in got.items():
            unsure = unsure or eye in out and out[eye]["mmhg"] != mmhg          # two targets for one eye
            out[eye] = {"mmhg": mmhg, "text": words, "said": raw[i]}
    if not about:
        return None, None
    return (None, " ".join(raw[i] for i in about)) if unsure else (out, None)


def goals(conn, patient_id, visit=None, shown=()):
    """{"OD": {"target": {"mmhg", "text", "said", "on"} | None, "unsure": {"said", "on"} | None, "highest": {"mmhg", "on", "amended"} | None}, "OS": ...}
    from the signed visits (only those before `visit`), or None for a patient who has neither glaucoma nor a target. `unsure`: newer words than the target that
    speak of one and were not understood; then nothing may be compared. `shown`: visits whose reading is in the audit log already."""
    problems = conn.execute("SELECT code, description FROM problems WHERE patient_id = %s AND status = 'active'", (patient_id,)).fetchall()
    known = any(re.match(r"H4[02]|Q15\.0", p["code"], re.I) if p["code"] else GLAUCOMA.search(p["description"]) and not re.search(r"\b(?:family|fh|fhx|no)\b", p["description"], re.I) for p in problems)
    e = visit or {"encounter_id": None, "date_of_service": None, "signed_at": None}
    rows = conn.execute(
        "SELECT e.encounter_id, e.patient_id, e.date_of_service, f.iop_od, f.iop_os, f.assessment_text, f.plan_text FROM encounters e JOIN clinical_findings f USING (encounter_id) "
        "WHERE e.patient_id = %(p)s AND e.encounter_id IS DISTINCT FROM %(e)s::uuid AND e.status IN ('signed', 'billed') "
        "AND (%(day)s::date IS NULL OR e.date_of_service < %(day)s OR (e.date_of_service = %(day)s AND e.signed_at < coalesce(%(at)s, now()))) ORDER BY e.date_of_service, e.signed_at",
        {"p": patient_id, "e": e["encounter_id"], "day": e["date_of_service"], "at": e["signed_at"]}).fetchall()
    notes = conn.execute("SELECT note_id, encounter_id, content->>'text' AS text, created_at::date AS day FROM notes WHERE kind = 'amendment' AND encounter_id = ANY(%s) ORDER BY created_at, version",
                         ([r["encounter_id"] for r in rows],)).fetchall()
    out = {eye: {"target": None, "unsure": None, "highest": None} for eye in ("OD", "OS")}
    source = {}                                                                 # which visit's or amendment's words stand on the page
    # in the order they were said: a note counts for the day of its visit, a correction for the day it was written
    words = [(r["date_of_service"], 0, r, None) for r in rows] + [(n["day"], 1, next(r for r in rows if r["encounter_id"] == n["encounter_id"]), n) for n in notes]
    for day, _, r, note in sorted(words, key=lambda x: x[:2]):
        got, unsure = stated(note["text"] if note else f"{r['assessment_text'] or ''}\n{r['plan_text'] or ''}")
        if note and not got and not unsure and any(source.get(eye, (None,))[0] is r for eye in ("OD", "OS")) and re.search(r"\d", note["text"]):
            unsure = note["text"]                                               # "The 18 should be 13": a correction of the very note that named the target
        for eye in out if unsure else ():
            out[eye]["unsure"], source["unsure" + eye] = {"said": unsure, "on": day}, (r, note)
        for eye, t in (got or {}).items():
            known = True
            out[eye].update(target={**t, "on": day}, unsure=None)
            source[eye] = (r, note)
            source.pop("unsure" + eye, None)
    for r in rows:
        for eye in ("OD", "OS"):
            value, top = r["iop_" + eye.lower()], out[eye]["highest"]
            if value is not None and (top is None or value >= top["mmhg"]):
                out[eye]["highest"] = {"mmhg": value, "on": r["date_of_service"], "amended": any(n["encounter_id"] == r["encounter_id"] for n in notes)}
                source["top" + eye] = (r, None)
    if not known:
        return None
    audit.read(conn, "encounters", [r for r, note in source.values() if not note and r["encounter_id"] not in shown], "encounter_id")
    audit.read(conn, "notes", [{**note, "patient_id": patient_id} for _, note in source.values() if note], "note_id")
    return out
