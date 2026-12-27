"""The visit assistant before the patient leaves the room: what is still open while the patient is here. Quiet lines beside the note and in the signing window, mostly none.

It is asked together with the comparison of listen.py, once there is a note, and answers in the same form. Three things, nothing else:
- they came for new flashes, floaters or a curtain, and the boxes for the vitreous and the retina are empty;
- a scan or a report on file that no physician has read, or that changed since;
- a disease or a treatment that needs a return visit, and none can be booked from this note (`returns.return_days`, what signing itself books with), none is due and none is booked.
The rule: a line says what THE RECORD holds (a box, a code, a row), never what somebody did or did not say, and never what to do. Nothing is written and nothing is held up.
Two versions that listened to the words were taken apart by their reviewers: "nobody said a word about the double vision", "nobody mentioned the pressure", "nothing about the retina was said" (BRVO, "HST at 2
o'clock", "Ta 28/27", "put her on Cosopt" are such words; "no change to latanoprost" and "return for an IOP check" are none). A list of words was wrong in both directions every time. Do not bring them back.
A pressure above its target is marked on the eye card, and orders that are still open stand under "Still open".
BEFORE REAL USE an eye doctor must confirm COMES_BACK and TREATED. They are ours.
"""
import datetime as dt
import re

from . import audit, returns

I = re.I
UNREAD = 2              # so many are named, the others counted
_AND_EYE = {"OD": ", right eye", "OS": ", left eye", "OU": ", both eyes"}

# ---------- new flashes, floaters, a curtain ----------

BEHIND = ("vitreous", "macula", "vessels", "periphery")       # boxes of the exam
_SEEN_THERE = re.compile(r"H3[0-6]|H4[34]|E(?:08|09|10|11|13)\.3|G43|G45|H53\.4|S05")       # a diagnosis of the back of the eye, or one that explains it: somebody has looked or knows
_CAME = re.compile(r"\b(?:flash(?:es|ing|ers)?|photopsias?|floaters?|cobwebs?|lightning|(?:black|dark) dots?|(?:black|dark) spots? (?:in (?:(?:my|his|her|the) )?vision|floating)|spots? floating|curtain|shadow|f ?[/&] ?f)\b", I)
# The part of the sentence that names it must consist of these words alone: "floaters for 10 years", "known floaters", "mom had floaters", "camera flash hurts" are another story.
_PLAIN = frozenset("new newer sudden suddenly started starting onset acute few many lots lot several more increasing increased and or with w a an the of in on at over across like flash flashes flashing floater floaters photopsia photopsias light lights lightning streak streaks "
                   "cobweb cobwebs curtain shadow black dark gray grey spot spots dot dots bug bugs floating coming down up side corner edge vision field peripheral temporal nasal my her his their right left both eye eyes od os ou re le f patient pt here for seeing sees see saw noticed "
                   "notices noticing having has have been is complains complaining reports reported c o co since x this last past yesterday today morning evening night week weekend monday tuesday wednesday thursday friday saturday sunday day days hour hours weeks wk wks one two three four five six "
                   "ago about blurry blurred vision also check exam cataract glaucoma diabetic annual evaluation urgent front got getting worse worsening when moving turning head after surgery yag states stating called calls walk big large huge single shower increase referred by fall car accident dilated visit missing flashers am pm".split())
_DENIED = re.compile(r"\b(?:den(?:y|ies|ied|ying)|ros|neg|negative)\b|\(-\)|\bw/o\b", I)            # for all that follows in the reason
_NOT = re.compile(r"\b(?:no|not|without|none)\b", I)                                                  # for the parts right behind it that do not say "new" themselves: "no pain, new floaters"
_NEW = re.compile(r"\b(?:new|sudden(?:ly)?|started|acute)\b", I)
_OVER = re.compile(r"\s*(?:no|none|not|resolved|gone|better|old|chronic|long ?standing|stable|unchanged|no changes?|(?:for|x) (?:many )?years|0)\s*", I)      # the part behind it: "floaters, stable"
_EYE_SHADOW = re.compile(r"\beye ?shadow\b|\bshadows? under\b", I)


def came_for(reason: str | None) -> bool:
    before = ""
    for sentence in re.split(r"[.;\n]", reason or ""):
        parts = re.split(r",| but ", sentence)
        for i, p in enumerate(parts):
            known = all(w in _PLAIN or w.isdigit() and int(w) and len(w) < 3 for w in re.findall(r"[a-z]+|\d+", p.lower()))
            if known and _CAME.search(p) and not _EYE_SHADOW.search(p) and not _DENIED.search(before + p) and not re.search(r"-\s*$", p) and not _OVER.fullmatch(",".join(parts[i + 1:i + 2])) and \
                    not any(_NOT.search(q) and (_CAME.search(q) or not _NEW.search(p)) for q in parts[:i]):
                return True
            before += p + ","
    return False


def unseen(reason: str | None, note: dict, codes: list[str]) -> list[dict]:
    if not came_for(reason) or any(note.get(f"{b}_{e}") for b in BEHIND for e in ("od", "os")) or any(_SEEN_THERE.match(c) for c in codes):
        return []
    words = " ".join(reason.split())
    return [_line("Reason for this visit", f"\u201c{words[:89] + '…' if len(words) > 90 else words}\u201d. In the exam the vitreous, macula, vessels and periphery are empty")]


# ---------- the way back ----------

# what brings a patient back: codes of the note or the problem list, and what was done today
COMES_BACK = re.compile(r"H40\.(?!0[03])|H42|H35\.32|H35\.34|H35\.35|H35\.81|E(?:08|09|10|11|13)\.3[1-5]|H34\.8|H34\.1|H15\.0|H20\.|H30\.|H44\.[01]|H16\.0|H33\.|H43\.1|H46|H47\.1|B00\.5|B02\.3")
TREATED = {"67028", "65855", "66761", "66821", "67105", "67145", "67210", "67228", "67220", "66982", "66984", "66987", "66988", "66989", "66991", "65222", "67108", "67113", "67036", "66170", "66180"}
# decided otherwise in so many words, or on the way to somebody else now. Whole wordings only: "tears as needed" and "letter to Dr. Patel" are no answer
_AS_NEEDED = re.compile(r"\W*(?:(?:return|follow[- ]?up|f/?u|rtc|rto|see (?:me|us))\b\W*)?(?:(?:only )?(?:as|if|when) needed|prn)(?: only)?\W*", I)
_RETURN_AS_NEEDED = re.compile(r"\b(?:return|follow[- ]?up|f/?u|rtc|rto|see (?:me|us)|(?:come|be) back)(?: to (?:the )?(?:clinic|office))?(?: only)? (?:(?:as|if|when) needed|prn)\b(?! (?:with|by) (?!me\b|us\b))", I)
_GOES = re.compile(r"\bto (?:the )?(?:(?-i:ER|ED|OR)\b|emergency (?:room|department)|hospital|stroke center)|\badmit(?:ted)? (?:to|her|him|today|now)\b|\b(?:call(?:ed)?|via) 911\b|\bhospice\b", I)
_NOT_THEM = re.compile(r"\b(?:if|unless|should|when|records?|fax(?:ed)?|consents?|letters?|reports?|notes?|scans?|images?)\b", I)      # "if severe pain, go to the ER", "records sent to the hospital"
_OTHER_CARE = re.compile(r"endocrin|diabet|primary|\bpcp\b|family|internist|low vision|cardio|rheum|dermat|allerg|nutrition|sleep|social work", I)       # a referral that takes nobody's eyes off our hands


def comes_back(codes: list[str], problems: list[str], done: list[str], plan: str | None, follow_up: str | None, ahead: bool, referred: bool = False) -> list[dict]:
    """ahead: a return is due or booked for this patient already. referred: this note sends the patient to another eye doctor (or to somebody we do not know). Whether the note holds a return visit is asked of the function that signing books with."""
    if ahead or referred or returns.return_days(follow_up, plan) or _AS_NEEDED.fullmatch(follow_up or "-") or _RETURN_AS_NEEDED.search(plan or "") or any(_GOES.search(s) and not _NOT_THEM.search(s) for s in re.split(r"[.;\n]", plan or "")):
        return []
    if not (any(COMES_BACK.match(c) for c in [*codes, *problems]) or set(done) & TREATED):
        return []
    return [_line("Return visit", "none can be booked from this note (it would need a time like \u201c3 months\u201d), and no other is due or booked")]


# ---------- what nobody has read ----------

KINDS = {"oct_macula": "OCT macula", "oct_nerve": "OCT optic nerve", "fundus_photo": "Fundus photos", "visual_field": "Visual field", "outside_report": "Outside report"}


def _scan(r: dict) -> str:
    """Put away with "Seen", a line stays away while it is this scan with these pictures: one more picture is news."""
    return f"{r['study_id']} {r['outdated']} {r.get('image_revision')}"


def unread(rows: list[dict]) -> list[dict]:
    """rows: newest first. Each is a line of its own (its id is in the key), also when three scans of one kind and day look the same."""
    out = [_line((f"Report: {r['title']}" if r["title"] else r["description"] or KINDS.get(r["kind"], "Scan")) + ("" if r["title"] else _AND_EYE.get(r["eye"], "")), "changed since a doctor read it" if r["outdated"] else "not read by a doctor yet", r["on"],
                 _scan(r)) for r in rows[:UNREAD]]
    if len(rows) > UNREAD:
        out.append(_line("Also not read", f"{len(rows) - UNREAD} more of this patient, or changed since", None, "more"))
        # "Seen" is kept for each of them: a line about fewer of the same ones is no news, a new one among them is
        out[-1]["parts"] = [_line("Also not read", "", None, _scan(r))["id"] for r in rows[UNREAD:]]
    return out


def _unread(conn, pid) -> list[dict]:
    """The rule of GET /imaging/unread, for this patient; those of an open visit stand on that visit, and one without any picture left is nothing to read."""
    rows = conn.execute(
        "SELECT s.study_id, s.kind, s.eye, s.description, coalesce(s.study_at::date, s.study_local::date, v.date_of_service, s.created_at::date) AS on, t.title, s.read_outdated_at IS NOT NULL AS outdated, s.image_revision FROM imaging_studies s LEFT JOIN encounters v ON v.encounter_id = s.encounter_id "
        "LEFT JOIN tasks t ON t.report_study_id = s.study_id WHERE s.patient_id = %s AND (s.encounter_id IS NULL OR v.status IN ('signed', 'billed')) AND (s.read_outdated_at IS NOT NULL OR s.read_revision IS NULL) "
        "AND EXISTS (SELECT 1 FROM imaging_instances i WHERE i.study_id = s.study_id AND i.status = 'stored') ORDER BY s.created_at DESC", (pid,)).fetchall()
    return audit.read(conn, "imaging_studies", rows, "study_id")


def _line(about: str, file: str, on: dt.date | None = None, key: str | None = None) -> dict:
    from .listen import _fact      # listen.py asks this module
    return {**_fact(about, "", file, on, key), "kind": "leaving"}


def lines(conn, e, body, shared: bool) -> list[dict]:
    """body: listen.Heard with the note. shared: two people had one chart, so whose scans and diseases these are is not certain."""
    f, billing = body.findings, body.billing
    codes = [c.code for c in (billing.icd10_codes if billing else [])]
    out = unseen(e["chief_complaint"], f.model_dump(), codes)
    if shared:
        return out
    pid = e["patient_id"]
    out += unread(_unread(conn, pid))
    if f.assessment_text or f.plan_text:
        # a return that is due counts whatever its day, except the one this visit was booked from (as signing does: a patient who has "left" is called again)
        ahead = conn.execute("SELECT EXISTS (SELECT 1 FROM recalls r WHERE patient_id = %(p)s AND status IN ('due', 'scheduled') AND NOT EXISTS (SELECT 1 FROM appointments a WHERE a.recall_id = r.recall_id AND a.encounter_id = %(e)s AND a.status = 'checked-in')) "
                             "OR EXISTS (SELECT 1 FROM appointments WHERE patient_id = %(p)s AND status = 'scheduled' AND starts_at::date >= %(day)s) AS yes", {"p": pid, "e": e["encounter_id"], "day": e["date_of_service"]}).fetchone()["yes"]
        problems = [r["code"] for r in conn.execute("SELECT code FROM problems WHERE patient_id = %s AND status = 'active' AND code IS NOT NULL", (pid,))]
        out += comes_back(codes, problems, [c.code for c in (billing.procedures if billing else [])], f.plan_text, body.follow_up, ahead, any(o.kind == "referral" and not _OTHER_CARE.search(o.title) for o in body.orders))
    return out
