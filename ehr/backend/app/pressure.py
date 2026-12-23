"""The target pressure of each eye, as a physician set it (migration 045), and the highest pressure measured here, for patients with glaucoma.

A target is never taken out of a note, not even as a number on a button. That was built three times, and each time a reviewer got a wrong or outdated target
out of ordinary notes ("Target 18 OU. Continue latanoprost. Scratch that."). So the newest signed words about a target are only SHOWN (`said`), and the
physician types the number once (pressure_routes.py). Showing too much costs a line; so does a sentence that is missed: nothing is compared with either."""
import re

from . import audit

LOWEST, HIGHEST = 5, 30      # mmHg: a target outside these is a slip (the same limits as in the table)
GLAUCOMA = re.compile(r"(?<!no )glaucoma|\bocular hypertension\b|\b(?:poag|ntg|pacg|ohtn|oht|xfg|pdg)\b", re.I)

_SENTENCES = re.compile(r"(?<!\bDr\.)(?<!\bvs\.)(?<=[.!?;])\s+(?=\S)|\n+")
_EYES = ((re.compile(r"\b(?:ou|both|each eye|bilateral\w*)\b|\bo\.u\."), {"OD", "OS"}), (re.compile(r"\bod\b|\bo\.d\.|\bright(?! now| away)\b"), {"OD"}), (re.compile(r"\bos\b|\bo\.s\.|\bleft\b"), {"OS"}))
_IOP = re.compile(r"\b(?:iops?|(?<!blood )pressures?|mm ?hg|(?:low|mid|high) teens|single digits)\b")
_TARGET = re.compile(r"\b(?:targets?|targeting|tgt)\b")
_GOAL = re.compile(r"\b(?:goals?|aim(?:s|ing)?)\b")                                                 # only beside a pressure
_ELSE = re.compile(r"\b(?:blood pressure|bp|a1c|glucose|sugar|refracti\w+|iol|lens|plano|emmetropia|weight|cm)\b")
_WISH = re.compile(r"\b(?:want|keep|needs?|should be|would like|like|desired|ideal\w*|acceptable|accept|prefer\w*|treat|lower|reduce|get|bring|drop|push|hold|limit|ceiling|no higher than|not to exceed)\b")
# "IOP at target", "above goal on 2 drops": today's pressure against the target, no word about the target itself
_STATE = re.compile(r"\b(?:at|above|over|below|under|near|within|meets?|met|reached|reach|achieved?|off|to) (?:the |his |her |their |our )?(?:iop |pressure )?(?:target|goal)(?: (?:iop|pressure|range))?\b(?! ?(?:of|is|was|<|≤|\(|\d))")
_TIMES = re.compile(r"\b\d+(?:[-–]\d+)?(?:\.\d+)? ?(?:%|mg|x|times?|days?|d|weeks?|wks?|w|months?|mos?|m|years?|yrs?|y|drops?|gtts?|meds)(?!\w)|\b\d*\.\d+\b|\b20/\d+")
_NEWS = re.compile(r"\d|\b(?:teens?|digits|eight|nine|ten|eleven|twelve|\w+teen|twenty|low\w*|high\w*|tight\w*|relax\w*|rais\w*|chang\w*|new|revis\w*|adjust\w*|reduc\w*|decreas\w*|increas\w*|come down|too|no longer|aggressive|strict\w*|disregard|cancel\w*)\b")
_CORRECTION = re.compile(r"\b(?:sorry|correct(?:ion|ed)|actually|scratch|disregard|ignore|strike|oops|make that|i mean\w*|instead)\b")
_BEHIND = re.compile(r"\b(?:\d{1,2}|teens?|cancel\w*|no,|too|that|this|it|only|instead|rather|wrong|same|but|unless|until|so|outdated|low\w*|high\w*)\b")


_PLAINLY = re.compile(r"\b(?:targets?|tgt|goals?|aim(?:ing)?(?: for)?)(?: iop| pressure)? ?(?:is |of |now |low )?(?:[<≤] ?)?\d{1,2}(?: ?(?:-|–|to) ?\d{1,2})?(?: or (?:less|lower|below))?,? (?:in |for )?(?:ou|od|os|both|right|left)\b")
_TEENS = re.compile(r"\b(?:low|mid|high) teens\b|\bsingle digits\b")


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


def said(text):
    """What one signed note says about the target pressure: (its own words, the eyes they are about), or None."""
    raw = [s.strip() for s in _SENTENCES.split((text or "").replace("\0", " ")) if s.strip()]
    plain = [re.sub(r"\s+", " ", re.sub(r"[:=]", " ", s.lower())) for s in raw]
    show = [i for i, s in enumerate(plain) if len(s) <= 1000 and _speaks(s)]
    if not show:
        return None
    # what may change it is shown with it: right behind it ("That is too high.", "Left eye 15."), and any correction further on ("Sorry, 15.")
    behind = [i for i in range(show[0] + 1, len(raw)) if _CORRECTION.search(plain[i]) or i - 1 in show and _BEHIND.search(_TIMES.sub(" ", plain[i]))]
    words = " ".join(raw[i] for i in sorted({*show, *behind}))
    named = [eyes for pattern, eyes in _EYES if pattern.search(words.lower())]
    return words if len(words) <= 240 else words[:239] + "…", set.union(*named) if named else {"OD", "OS"}


def current(conn, patient_id, at=None):
    """{eye: row} of the targets in force (at the time `at`): the newest row of each eye, also one that took the target away."""
    rows = conn.execute("SELECT DISTINCT ON (t.eye) t.*, t.set_at::date AS on, u.full_name AS by FROM iop_targets t JOIN users u ON u.user_id = t.set_by "
                        "WHERE t.patient_id = %s AND t.set_at <= coalesce(%s, 'infinity'::timestamptz) ORDER BY t.eye, t.set_at DESC", (patient_id, at)).fetchall()
    return {r["eye"]: r for r in audit.read(conn, "iop_targets", rows, "target_id")}


def _in_force(words, now):
    """The words name one number beside the pressures of that day, and it is the target of both eyes already: nothing new."""
    s = re.sub(r"\b(?:iops?|pressures?|today|currently|now)(?: (?:is|was|today))? \d{1,2}(?: ?(?:/|and) ?\d{1,2})?\b", " ", _TIMES.sub(" ", re.sub(r"[:=]", " ", words.lower())))
    if re.search(r"\b(?:iops?|pressures?) (?:target|goal)|(?:target|goal)\w* (?:iops?|pressures?)", words.lower()):
        s = _TIMES.sub(" ", words.lower())                                      # "Target IOP 18": that number is no reading
    numbers = set(re.findall(r"\b\d{1,2}\b", s))
    return len(numbers) == 1 and len(now) == 2 and all(str(r["mmhg"]) in numbers for r in now.values()) and not re.search(r"\b(?:low\w*|tight\w*|high\w*|teens|too|only|not?|sorry|but)\b", s)


def goals(conn, patient_id, visit=None, shown=()):
    """{"OD": {"target": {"mmhg", "on", "by"} | None, "highest": {"mmhg", "on", "amended"} | None}, "OS": ..., "words": [{"said", "on", "amended"}]} as it stood when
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
        "SELECT e.encounter_id, e.patient_id, e.date_of_service, e.signed_at, f.iop_od, f.iop_os, f.assessment_text, f.plan_text FROM encounters e JOIN clinical_findings f USING (encounter_id) "
        "WHERE e.patient_id = %(p)s AND e.encounter_id IS DISTINCT FROM %(e)s::uuid AND e.status IN ('signed', 'billed') AND (%(day)s::date IS NULL OR e.date_of_service <= %(day)s) "
        "AND e.signed_at < coalesce(%(at)s, 'infinity'::timestamptz) ORDER BY e.date_of_service, e.signed_at",
        {"p": patient_id, "e": e["encounter_id"], "day": e["date_of_service"], "at": e["signed_at"]}).fetchall()
    notes = conn.execute("SELECT note_id, encounter_id, content->>'text' AS text, created_at, created_at::date AS day FROM notes WHERE kind = 'amendment' AND encounter_id = ANY(%s) "
                         "AND created_at < coalesce(%s, 'infinity'::timestamptz)", ([r["encounter_id"] for r in rows], e["signed_at"])).fetchall()
    amended = {n["encounter_id"] for n in notes}
    out = {eye: {"target": {k: now[eye][k] for k in ("mmhg", "on", "by")} if eye in now and now[eye]["mmhg"] else None, "highest": None} for eye in ("OD", "OS")}
    out["words"], left = [], {"OD", "OS"}
    # newest first, by the day of the visit or of the correction; for each eye the newest words about it
    texts = [(r["date_of_service"], r["signed_at"], f"{r['assessment_text'] or ''}\n{r['plan_text'] or ''}", r, None) for r in rows] + [(n["day"], n["created_at"], n["text"], None, n) for n in notes]
    for day, _, text, row, note in sorted(texts, key=lambda t: t[:2], reverse=True):
        words, eyes = said(text) or ("", set())
        if any(eye not in now or now[eye]["on"] < day for eye in eyes & left) and not _in_force(words, now):
            out["words"].append({"said": words, "on": day, "amended": bool(row) and row["encounter_id"] in amended})
            if note:
                audit.read(conn, "notes", [{**note, "patient_id": patient_id}], "note_id")
            elif row["encounter_id"] not in shown:
                audit.read(conn, "encounters", [row], "encounter_id")
        left -= eyes
        if not left:
            break
    top = {}
    for r in rows:
        for eye in ("OD", "OS"):
            value = r["iop_" + eye.lower()]
            if value is not None and (eye not in top or value >= top[eye]["iop_" + eye.lower()]):
                top[eye] = r
    for eye, r in top.items():
        out[eye]["highest"] = {"mmhg": r["iop_" + eye.lower()], "on": r["date_of_service"], "amended": r["encounter_id"] in amended}
    audit.read(conn, "encounters", [r for r in top.values() if r["encounter_id"] not in shown], "encounter_id")
    return out
