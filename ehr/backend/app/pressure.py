"""The target pressure of each eye, as a physician set it (migration 045), and the highest pressure measured here, for patients with glaucoma.

A target is never taken out of a note by itself. That was tried: two reviewers got wrong or outdated targets out of ordinary sentences ("IOP above target
at 24", "Target 18. ... 15 in the left eye."), however strict the rules were. So the newest signed words about a target are SHOWN (`said`), and where one plain
sentence says it all, a button offers exactly that ("Set target 18, both eyes"). Only the press, or a number typed in, sets it (pressure_routes.py)."""
import re

from . import audit

LOWEST, HIGHEST = 5, 30      # mmHg: a target outside these is something else, or a slip (the same limits as in the table)
_WORDS = {w: n for n, w in enumerate("eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split(), 8)}
_NUMBER = re.compile(r"\btwenty[ -](one|two|three|four)\b|\b(" + "|".join(_WORDS) + r")\b")

# ---------- which sentences speak of a target pressure at all ----------
_TARGET = re.compile(r"\b(?:target\w*|tgt)\b")
_GOAL = re.compile(r"\b(?:goals?|aim(?:s|ing)?)\b")                               # only beside a pressure or a number of one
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

# of the sentences that could not be read, these are worth showing: they may set or change a target ("IOP at target, field stable" does not)
_NEWS = re.compile(r"\d|\b(?:teens|digits|lower\w*|higher|tight\w*|relax\w*|rais\w*|chang\w*|new|revis\w*|adjust\w*|reduc\w*|decreas\w*|increas\w*|come down|too|no longer|no target|cancel\w*)\b")
GLAUCOMA = re.compile(r"(?<!no )glaucoma|\bocular hypertension\b|\b(?:poag|ntg|pacg|ohtn|oht|xfg|pdg)\b", re.I)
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
    return bool(_TARGET.search(s) or _GOAL.search(s) and (_IOP.search(s) or _LOWER.search(s) or re.search(r"\b(?:[5-9]|[12]\d)\b", _TIMES.sub(" ", s))))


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


def said(text):
    """What one signed note says about the target: None = nothing worth showing; else (its words, {eye: mmHg}) or (its words, None) when they are not
    completely plain, or when anything else in the note may touch them: then the physician reads them and types the number."""
    raw = [s.strip() for s in _SENTENCES.split(text or "") if s.strip()]
    plain = [_plain(s) for s in raw]
    one_eye = any(re.search(r"\bo[ds]\b", p) for p in plain)
    show, offer = set(), {}
    for i, s in enumerate(plain):
        got = _read(s)
        if got == {} or got is None and not _NEWS.search(_TIMES.sub(" ", s.replace("no change", " "))):
            continue
        show.add(i)
        if i and raw[i - 1].endswith(":"):                                      # "If the field progresses:", "Right eye:"
            show.add(i - 1)
            got = None
        if got and "" in got:                                                   # no eye was said: both, unless one eye is spoken of anywhere
            got.pop("")
            if one_eye:
                got = None
        if got:                                                                 # "Target 18 OU, OCT worse so 14": another number behind it
            known = " ".join(v[1] for v in got.values()).replace("–", " ").split()
            behind = re.split(_TARGET.pattern + "|" + _GOAL.pattern, _TIMES.sub(" ", s), maxsplit=1)[-1]
            if any(LOWEST <= int(n) <= HIGHEST and n not in known for n in re.findall(r"\b\d{1,2}\b", behind)):
                got = None
        if got is None or offer is None or any(offer.get(eye, v[0]) != v[0] for eye, v in got.items()):
            offer = None
        else:
            offer.update({eye: v[0] for eye, v in got.items()})
    if not show:
        return None
    more = set()
    for i in range(min(show) + 1, len(raw)):
        # the sentence right behind it is shown too, unless it is a plain order ("Outdated."). It takes the button away when it may be about the target
        # ("That is too high.", "So 14."), and so does any later one with a number that could be one.
        number = any(LOWEST <= int(n) <= HIGHEST for n in re.findall(r"\b\d{1,2}\b", _TIMES.sub(" ", plain[i])))
        behind = i - 1 in show and i not in show
        if i in show or not number and not (behind and plain[i]):
            continue
        if number or re.search(r"\bso\b", plain[i]) or _TOUCHES.search(plain[i]):
            offer = None
        elif _harmless(plain[i]) or _only(_DISEASE, plain[i].replace(",", " ")):
            continue
        more.add(i)
    words = " ".join(raw[i] for i in sorted(show | more))
    return (words, offer or None) if len(words) <= 240 else (words[:239] + "…", None)


def current(conn, patient_id, at=None):
    """{eye: row} of the targets in force (at the time `at`): the newest row of each eye, also one that took the target away."""
    rows = conn.execute("SELECT DISTINCT ON (t.eye) t.*, t.set_at::date AS on, u.full_name AS by FROM iop_targets t JOIN users u ON u.user_id = t.set_by "
                        "WHERE t.patient_id = %s AND t.set_at <= coalesce(%s, 'infinity'::timestamptz) ORDER BY t.eye, t.set_at DESC", (patient_id, at)).fetchall()
    return {r["eye"]: r for r in audit.read(conn, "iop_targets", rows, "target_id")}


def goals(conn, patient_id, visit=None, shown=()):
    """{"OD": {"target": {"mmhg", "on", "by"} | None, "highest": {"mmhg", "on", "amended"} | None}, "OS": ..., "words": {"said", "on", "offer"} | None} as it stood
    before `visit` (or now), or None for a patient who has neither glaucoma nor a target. `words`: signed words about a target that are newer than the
    target in force and say something else. `shown`: visits whose reading is in the audit log already."""
    problems = conn.execute("SELECT code, description FROM problems WHERE patient_id = %s AND status = 'active'", (patient_id,)).fetchall()
    glaucoma = any(re.match(r"H4[02]|Q15\.0", p["code"], re.I) if p["code"] else GLAUCOMA.search(p["description"]) and not re.search(r"\b(?:family|fh|fhx)\b", p["description"], re.I) for p in problems)
    e = visit or {"encounter_id": None, "date_of_service": None, "signed_at": None}
    now = current(conn, patient_id, e["signed_at"])
    rows = conn.execute(
        "SELECT e.encounter_id, e.patient_id, e.date_of_service, e.signed_at, f.iop_od, f.iop_os, f.assessment_text, f.plan_text FROM encounters e JOIN clinical_findings f USING (encounter_id) "
        "WHERE e.patient_id = %(p)s AND e.encounter_id IS DISTINCT FROM %(e)s::uuid AND e.status IN ('signed', 'billed') "
        "AND (%(day)s::date IS NULL OR e.date_of_service < %(day)s OR (e.date_of_service = %(day)s AND e.signed_at < coalesce(%(at)s, now()))) ORDER BY e.date_of_service, e.signed_at",
        {"p": patient_id, "e": e["encounter_id"], "day": e["date_of_service"], "at": e["signed_at"]}).fetchall()
    notes = conn.execute("SELECT note_id, encounter_id, content->>'text' AS text, created_at, created_at::date AS day FROM notes WHERE kind = 'amendment' AND encounter_id = ANY(%s) "
                         "AND created_at <= coalesce(%s, 'infinity'::timestamptz)", ([r["encounter_id"] for r in rows], e["signed_at"])).fetchall()
    out = {eye: {"target": {k: now[eye][k] for k in ("mmhg", "on", "by")} if eye in now and now[eye]["mmhg"] else None, "highest": None} for eye in ("OD", "OS")}
    out["words"] = None
    # newest first, by the time they were signed
    texts = [(r["signed_at"], r["date_of_service"], f"{r['assessment_text'] or ''}\n{r['plan_text'] or ''}", r, None) for r in rows] + [(n["created_at"], n["day"], n["text"], None, n) for n in notes]
    for at, day, text, row, note in sorted(texts, key=lambda t: t[0], reverse=True):
        found = said(text)
        if found:
            words, offer = found
            older = [eye for eye in ("OD", "OS") if eye not in now or now[eye]["set_at"] < at]                   # the target in force is older than these words
            offer = offer and {eye: n for eye, n in offer.items() if eye in older and now.get(eye, {}).get("mmhg") != n}
            if offer or offer is None and len(older) == 2 and (glaucoma or now):
                out["words"] = {"said": words, "on": day, "offer": offer}
                if note:
                    audit.read(conn, "notes", [{**note, "patient_id": patient_id}], "note_id")
                elif row["encounter_id"] not in shown:
                    audit.read(conn, "encounters", [row], "encounter_id")
            break
    if not (glaucoma or now or out["words"]):
        return None
    top = {}
    for r in rows:
        for eye in ("OD", "OS"):
            value = r["iop_" + eye.lower()]
            if value is not None and (eye not in top or value >= top[eye]["iop_" + eye.lower()]):
                top[eye] = r
    for eye, r in top.items():
        out[eye]["highest"] = {"mmhg": r["iop_" + eye.lower()], "on": r["date_of_service"], "amended": any(n["encounter_id"] == r["encounter_id"] for n in notes)}
    audit.read(conn, "encounters", [r for r in top.values() if r["encounter_id"] not in shown], "encounter_id")
    return out
