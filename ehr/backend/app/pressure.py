"""The target pressure of each eye, as a physician set it (migration 045), and the highest pressure measured here, for patients with glaucoma.

A target is never taken out of a note, not even as a number on a button. That was built three times, and each time a reviewer got a wrong or outdated target
out of ordinary notes ("Target 18 OU. Continue latanoprost. Scratch that."). So the newest signed words about a target are only SHOWN (`said`), and the
physician types the number once (pressure_routes.py). Showing too much costs a line; so does a sentence that is missed: nothing is compared with either."""
import re

from . import audit, test_results

LOWEST, HIGHEST = 5, 30      # mmHg: a target outside these is a slip (the same limits as in the table)
GLAUCOMA = re.compile(r"(?<!no )glaucoma|\bocular hypertension\b|\b(?:poag|ntg|pacg|ohtn|oht|xfg|pdg)\b", re.I)

_SENTENCES = re.compile(r"(?<!\bDr\.)(?<!\bvs\.)(?<=[.!?;])\s+(?=\S)|\n+")
_EYES = ((re.compile(r"\b(?:ou|both|each eye|bilateral\w*)\b|\bo\.u\."), {"OD", "OS"}), (re.compile(r"\bod\b|\bo\.d\.|\bright(?! now| away)\b"), {"OD"}), (re.compile(r"\bos\b|\bo\.s\.|\bleft\b"), {"OS"}))
_IOP = re.compile(r"\b(?:iops?|(?<!blood )pressures?|mm ?hg|(?:low|mid|high)[ -]teens|single digits)\b")
_TARGET = re.compile(r"\b(?:targets?|targeting|tgt)\b")
_GOAL = re.compile(r"\b(?:goals?|aim(?:s|ing)?)\b")                                                 # only beside a pressure
_ELSE = re.compile(r"\b(?:blood pressure|bp|a1c|glucose|sugar|refracti\w+|iol|lens|plano|emmetropia|weight|cm)\b")
_WISH = re.compile(r"\b(?:want|keep|maintain|needs?|should|stay|would like|like|desired|ideal\w*|acceptable|accept|prefer\w*|treat|lower|reduce|get|bring|drop|push|hold|limit|ceiling|no higher than|not to exceed)\b")
# "IOP at target", "above goal on 2 drops": today's pressure against the target, no word about the target itself
_STATE = re.compile(r"\b(?:at|above|over|below|under|near|within|meets?|met|reached|reach|achieved?|off|to) (?:the |his |her |their |our )?(?:iop |pressure )?(?:target|goal)(?: (?:iop|pressure|range))?\b(?! ?(?:of|is|was|<|≤|\(|\d))")
_TIMES = re.compile(r"\b\d+(?:[-–]\d+)?(?:\.\d+)? ?(?:%|mg|x|times?|days?|d|weeks?|wks?|w|months?|mos?|m|years?|yrs?|y|drops?|gtts?|meds)(?!\w)|\b\d*\.\d+\b|\b20/\d+|\b(?:24|30|10)-2\b")
_NEWS = re.compile(r"\d|\b(?:teens?|digits|eight|nine|ten|eleven|twelve|\w+teen|twenty|low\w*|high\w*|tight\w*|relax\w*|rais\w*|chang\w*|new|revis\w*|adjust\w*|reduc\w*|decreas\w*|increas\w*|come down|too|no longer|aggressive|strict\w*|disregard|cancel\w*)\b")
_CORRECTION = re.compile(r"\b(?:sorry|correct(?:ion|ed)|actually|scratch|disregard|ignore|strike|oops|make (?:that|it)|wait|mistake|apologies|should (?:be|read)|i mean\w*|instead)\b")
_READING = re.compile(r"(?:the )?(?:iops?|pressures?|today|currently|tmax|oct|rnfl|hvf|vf|fields?|visual fields?|pachy\w*|cct|c/d)\b")      # a sentence that starts so holds numbers of its own
_EYE_VALUE = re.compile(r"(?:(?:for|in) )?(?:the )?(?:left|right|od|os)(?: eye)?,? (?:\d{1,2}|\w+teen|twelve|eleven|ten|low|mid)\b|\d{1,2} (?:in |for )?(?:the )?(?:left|right|od|os)\b")
_NUMBER = re.compile(r"\b\d{1,2}\b|teens?\b")
_BEHIND = re.compile(r"\b(?:cancel\w*|no,|too|that|this|it|only|instead|rather|wrong|same|but|unless|until|so|outdated|low\w*|high\w*)\b")


_PLAINLY = re.compile(r"\b(?:targets?|tgt|goals?|aim(?:ing)?(?: for)?)(?: iop| pressure)? ?(?:is |of |now |low )?(?:[<≤] ?)?\d{1,2}(?: ?(?:-|–|to) ?\d{1,2})?(?: or (?:less|lower|below))?,? (?:in |for )?(?:ou|od|os|both|right|left)\b|"
                      r"\bgoals? (?:(?:is|of|now|under|below|less than|<=?|≤) ?)*[12]\d(?! ?(?:%|/|-|glasses|hours|minutes|lbs?|pounds|cm))\b")
_TEENS = re.compile(r"\b(?:low|mid|high)[ -]teens\b|\bsingle digits\b")


def _speaks(s):
    """Does this sentence (small letters, no colons) say something about a target pressure?"""
    s = _TIMES.sub(" ", s.replace("no change", " "))
    if _PLAINLY.search(s):
        return True
    if _ELSE.search(s) and not _IOP.search(s):
        return False
    rest = _STATE.sub(" ", s)
    named = _TARGET.search(rest) or _GOAL.search(rest) and _IOP.search(s)
    if _TEENS.search(rest) and not re.search(r"\b(?:iops?|pressures?)\b", s):
        return True
    return bool(named and _NEWS.search(rest) or _IOP.search(s) and _WISH.search(rest) and re.search(r"\b\d{1,2}\b|\bteens\b|\bsingle digits\b", rest))


def _plain(s):
    s = re.sub(r"(?<=\d)(?=mm ?hg)", " ", re.sub(r"\s+", " ", re.sub(r"[:=]", " ", s.lower())))
    return re.sub(r"\b((?:targets?|goals?|iops?|pressures?)(?: (?:iops?|pressures?|of|is|are|now)){0,3}) ?(\d\d)/(\d\d)\b", r"\1 \2 / \3", s)      # "Target 20/14" is no vision


def _cut(words, around=0):
    start = max(0, around - 80) if len(words) > 400 else 0
    return ("…" if start else "") + words[start:start + 400] + ("…" if len(words) > start + 400 else "")


def said(text):
    """What one signed note says about the target pressure: (its own words, the eyes they are about, whether they surely are about the target), or None."""
    raw = [s.strip() for s in _SENTENCES.split((text or "").replace("\0", " ")) if s.strip()]
    plain = [_plain(s) for s in raw]
    show = [i for i, s in enumerate(plain) if _speaks(s)]
    if not show:
        return None
    # what may change it is shown with it: right behind it ("That is too high.", "So 14."), and any correction or value of an eye further on ("Sorry, 15.", "Left eye 14.")
    behind = [i for i in range(show[0] + 1, len(raw)) if _CORRECTION.search(plain[i]) or _EYE_VALUE.match(_TIMES.sub(" ", plain[i]))
              or i - 1 in show and (_BEHIND.search(plain[i]) or _NUMBER.search(_TIMES.sub(" ", plain[i])) and not _READING.match(plain[i]))]
    words = " ".join(raw[i] for i in sorted({*show, *behind}))
    named = [eyes for pattern, eyes in _EYES if pattern.search(words.lower())]
    return words, set.union(*named) if named else {"OD", "OS"}, any(p.search(plain[i]) for i in show for p in (_TARGET, _GOAL, _TEENS))


def current(conn, patient_id, at=None):
    """{eye: row} of the targets in force (at the time `at`): the newest row of each eye, also one that took the target away."""
    rows = conn.execute("SELECT DISTINCT ON (t.eye) t.*, t.set_at::date AS on, u.full_name AS by FROM iop_targets t JOIN users u ON u.user_id = t.set_by "
                        "WHERE t.patient_id = %s AND t.set_at <= coalesce(%s, 'infinity'::timestamptz) ORDER BY t.eye, t.set_at DESC", (patient_id, at)).fetchall()
    return {r["eye"]: r for r in audit.read(conn, "iop_targets", rows, "target_id")}


_N = r"(\d{1,2})(?: ?mm ?hg)?"
_SAME = re.compile(rf"(?:(?:poag|ntg|oht|ohtn|glaucoma)?,? ?(?:ou|both eyes)?,? ?(?:mild|moderate|severe)?(?: stage)?,? ?)(?:target|goal)(?: iop| pressure)?(?: (?:remains|unchanged at|of|is))? ?(?:"
                   rf"{_N}(?:,? (?:ou|both eyes|in both eyes))?|(?P<od>\d{{1,2}})(?: mm ?hg)? (?:od|right(?: eye)?)(?:,| and|;)? (?P<os>\d{{1,2}})(?: mm ?hg)? (?:os|left(?: eye)?)|"
                   rf"od (?P<od2>\d{{1,2}}),? os (?P<os2>\d{{1,2}})|(?P<r>\d{{1,2}})(?: mm ?hg)?,? (?:od|right eye)|(?P<l>\d{{1,2}})(?: mm ?hg)?,? (?:os|left eye))"
                   r"(?:,? (?:iop )?(?:at target|continue \w+(?: (?:ou|od|os))?))?")


def _in_force(words, now):
    """Every sentence of the words names the targets in force and nothing else ("Target 18 OU."): nothing new. Anything else is shown."""
    have = {eye: r["mmhg"] for eye, r in now.items()}
    for s in _SENTENCES.split(words):
        m = _SAME.fullmatch(_plain(s).strip(" .;"))
        if not m:
            return False
        od, os = m["od"] or m["od2"] or m["r"] or m[1], m["os"] or m["os2"] or m["l"] or m[1]
        if any(n and have.get(eye) != int(n) for eye, n in (("OD", od), ("OS", os))):
            return False
    return True


def goals(conn, patient_id, visit=None, shown=()):
    """{"OD": {"target": {"mmhg", "on", "by"} | None, "highest": {"mmhg", "on", "amended"} | None}, "OS": ..., "words": [{"said", "on", "amended"}], "tests": the same for corneal thickness and the angle} as it stood when
    `visit` was signed (or now), or None for a patient who has neither glaucoma nor a target. `words`: signed on a later day than the target of an eye was set, or while
    it has none. `shown`: visits whose reading is in the audit log already."""
    e = visit or {"encounter_id": None, "date_of_service": None, "signed_at": None, "status": None}
    if e["status"] == "cancelled":
        return None
    now = current(conn, patient_id, e["signed_at"])
    if not now:
        problems = conn.execute("SELECT code, description FROM problems WHERE patient_id = %s AND status = 'active'", (patient_id,)).fetchall()
        if not any(re.match(r"H4[02]|Q15\.0", p["code"], re.I) if p["code"] else GLAUCOMA.search(p["description"]) and not re.search(r"\b(?:family|fh|fhx)\b", p["description"], re.I) for p in problems):
            return None
    rows = conn.execute(
        "SELECT e.encounter_id, e.patient_id, e.date_of_service, e.signed_at, f.iop_od, f.iop_os, f.assessment_text, f.plan_text, f.test_results FROM encounters e JOIN clinical_findings f USING (encounter_id) "
        "WHERE e.patient_id = %(p)s AND e.encounter_id IS DISTINCT FROM %(e)s::uuid AND e.status IN ('signed', 'billed') AND (%(day)s::date IS NULL OR e.date_of_service <= %(day)s) "
        "AND e.signed_at < coalesce(%(at)s, 'infinity'::timestamptz) ORDER BY e.date_of_service, e.signed_at",
        {"p": patient_id, "e": e["encounter_id"], "day": e["date_of_service"], "at": e["signed_at"]}).fetchall()
    notes = conn.execute("SELECT note_id, encounter_id, content->>'text' AS text, content ? 'billing_codes' AS billing, created_at, created_at::date AS day FROM notes WHERE kind = 'amendment' AND NOT content ? 'glasses' AND encounter_id = ANY(%s) "
                         "AND created_at < coalesce(%s, 'infinity'::timestamptz)", ([r["encounter_id"] for r in rows], e["signed_at"])).fetchall()
    amended = {n["encounter_id"]: max(m["created_at"] for m in notes if m["encounter_id"] == n["encounter_id"]) for n in notes}
    target_in = {r["encounter_id"]: said(f"{r['assessment_text'] or ''}\n{r['plan_text'] or ''}") for r in rows}
    out = {eye: {"target": {k: now[eye][k] for k in ("mmhg", "on", "by")} if eye in now and now[eye]["mmhg"] else None, "highest": None} for eye in ("OD", "OS")}
    out["words"], left = [], {"OD", "OS"}
    # newest first, by the day of the visit or of the correction; for each eye the newest words about it
    texts = [(r["date_of_service"], r["signed_at"], target_in[r["encounter_id"]], r, None) for r in rows]
    for n in notes:                                                             # "Correction: 14, not 18.": of a note that speaks of a target, a number is enough
        texts.append((n["day"], n["created_at"], said(n["text"]) or ((n["text"], {"OD", "OS"}, False) if target_in[n["encounter_id"]] and _NUMBER.search(_TIMES.sub(" ", _plain(n["text"] or ""))) else None), None, n))
    for day, at, found, row, note in sorted(texts, key=lambda t: t[:2], reverse=True):
        if not found or not left or len(out["words"]) > 2:
            continue
        words, eyes, sure = found
        news = lambda eye: eye not in now or now[eye]["on"] < day or now[eye]["on"] == day and now[eye]["set_at"] < at   # noqa: E731,B023   # said after the target was set
        corrected = row and row["encounter_id"] in amended and any(now[eye]["set_at"] < amended[row["encounter_id"]] for eye in now)
        if any(news(eye) for eye in eyes & left) and (corrected or not _in_force(words, now)):
            m = _TARGET.search(words.lower()) or _GOAL.search(words.lower()) or _IOP.search(words.lower())
            out["words"].append({"said": _cut(words, m.start() if m else 0), "on": day, "amended": bool(row) and row["encounter_id"] in amended})
            if note:
                audit.read(conn, "notes", [{**note, "patient_id": patient_id}], "note_id")
            elif row["encounter_id"] not in shown:
                audit.read(conn, "encounters", [row], "encounter_id")
        if sure:                                                                # "IOP 17, keep the drops" is no word about the target: go on looking
            left -= eyes
    top = {}
    for r in rows:
        for eye in ("OD", "OS"):
            value = r["iop_" + eye.lower()]
            if value is not None and (eye not in top or value >= top[eye]["iop_" + eye.lower()]):
                top[eye] = r
    for eye, r in top.items():
        out[eye]["highest"] = {"mmhg": r["iop_" + eye.lower()], "on": r["date_of_service"], "amended": r["encounter_id"] in amended}
    # corneal thickness and the angle, in the newest signed words of a visit, with the corrections of its note beside them
    out["tests"] = test_results.of_the_eye((r["test_results"], {"on": r["date_of_service"], "amended": r["encounter_id"] in amended, "row": r},
                                            [(n["text"], {"on": n["day"], "amended": False, "row": n}) for n in sorted(notes, key=lambda n: n["created_at"]) if n["encounter_id"] == r["encounter_id"] and not n["billing"]]) for r in reversed(rows))
    used = [t.pop("row") for t in out["tests"]]
    audit.read(conn, "notes", list({r["note_id"]: {**r, "patient_id": patient_id} for r in used if "note_id" in r}.values()), "note_id")
    audit.read(conn, "encounters", list({r["encounter_id"]: r for r in [*top.values(), *(u for u in used if "note_id" not in u)] if r["encounter_id"] not in shown}.values()), "encounter_id")
    return out
