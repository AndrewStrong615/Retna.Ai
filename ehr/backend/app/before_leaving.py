"""The visit assistant before the patient leaves the room: what is still open while the patient is here. Quiet lines beside the note and in the signing window, mostly none.

It is asked together with the comparison of listen.py, once there is a note, and answers in the same form. Four things, nothing else:
- they came for flashes, floaters or a curtain, and neither the words nor the note say anything about the vitreous or the retina;
- a pressure clearly above the target, or above PRESSURE without one, that neither the words nor the note mention;
- a scan or a report on file that no physician has read;
- a disease or a treatment that needs a return visit, and none can be booked from this note (`returns.return_days`, what signing itself does), none is booked and none is due.
The rules: a line is a FACT that this module can prove, never an opinion about the words, and never what to do; nothing is written and nothing is held up.
A first version named every complaint "nobody said a word about" and every old order "nobody spoke of": of 188 ordinary visits that needed no line its reviewer got one on 36 to 131, because no
list of words knows all the ways to speak about double vision or an MRI. Do not bring that back. Orders that are still open stand on the visit anyway ("Still open").
BEFORE REAL USE an eye doctor must confirm the limits and lists: PRESSURE, ABOVE, COMES_BACK, TREATED. They are ours.
"""
import datetime as dt
import re

from . import audit, cds, deid, pressure, pressure_change, returns
from . import scribe_review as sr
from .call_words import worrying

I = re.I
UNREAD = 2              # so many are named, the others counted
PRESSURE = 30           # mmHg: above it, for an eye without a target
ABOVE = 2               # mmHg above a target that are not worth a line: two measurements of one eye differ by as much
SOON = 14               # days: a return that is due so soon is most likely this visit
EYES = {"OD": "Right eye", "OS": "Left eye"}
_AND_EYE = {"OD": ", right eye", "OS": ", left eye", "OU": ", both eyes"}

# ---------- flashes, floaters, a curtain ----------

BEHIND = ("vitreous", "macula", "vessels", "periphery")       # boxes of the exam
_CAME = re.compile(r"\b(?:flash(?:es|ing)?|photopsias?|floaters?|(?<!eye )shadow|curtain)\b", I)
_NOT_CAME = re.compile(r"\b(?:flash burns?|weld\w*|eye ?shadow|make ?up|gone|resolved|unchanged|stable|chronic|for (?:many )?years|post[- ]?op\w*|after (?:\w+ ){0,3}(?:surgery|injection|eylea|avastin|vitrectomy|laser))\b", I)
# Any of these words, wherever they stand, may be about the back of the eye or about what they came for.
_BACK = re.compile(r"\b(?:flash|photops|floater|curtain|shadow|veil|vitr|vit\b|pvds?\b|weiss|syneresis|asteroid|shafer|tobacco|retin|macul|fove|fundus|fundi|periph|vessel|dfe\b|dilat|depress|indirect|bio\b|90 ?d\b|78 ?d\b|optos|b[- ]?scan|ultraso|rds?\b|"
                   r"detach|attached|holes?\b|breaks?\b|(?:no|or|retinal|horseshoe|operculated|giant) tears?\b|tears? (?:at|on|in|od|os|or)\b|lattice|h[a]?emorrh|vh\b|bleed|pdr\b|npdr|migraine|aura|scotoma|amaurosis|tia\b|stroke|hemianop|field|hvf|confrontation|naion|neuropath|"
                   r"uveitis|gas\b|oil\b|bubble|silicone|ozurdex|pellet|buckle|laser|pco\b|capsul|yag)", I)


def unseen(reason: str | None, note: dict, said: str) -> list[dict]:
    """New flashes, floaters or a curtain mean a look at the retina. Nothing of it was said or written down: that is a fact, whatever was seen."""
    if not reason or not said.strip() or not _CAME.search(reason) or _NOT_CAME.search(reason) or not {"flashes", "floaters", "a curtain or shadow"} & set(worrying(reason)):
        return []
    if any(note.get(f"{b}_{e}") for b in BEHIND for e in ("od", "os")) or _BACK.search(said):
        return []
    words = " ".join(reason.split())
    return [_line("Reason for this visit", f"\u201c{words[:89] + '…' if len(words) > 90 else words}\u201d. Nothing about the vitreous or the retina is in the note")]


# ---------- the pressure ----------

_SPOKEN = re.compile(r"\b(?:iops?\b|(?<!blood )pressures?\b|(?:ocular )?tensions?\b(?! head)|ocular hypert|ohtn?\b|target|mm ?hg|applanat|goldmann|gat\b|tono|t ?[=:]? ?\d\d\b|"
                     r"slt\b|lpi\b|iridotom|trab|tube\b|shunt|cyclophoto|cpc\b|migs\b|istent|hydrus|diamox|acetazolamide|steroid resp)", I)
_CHANGE = re.compile(r"\b(?:add|start|switch|chang|replac|increas|restart|resum|begin|trial|try)", I)


def _changes(text: str) -> bool:
    """A drop against pressure is started or changed: then somebody has thought about it."""
    return any(_CHANGE.search(s) and pressure_change.lowers(s) for a, b in sr.sentences(text) for s in [text[a:b]])


def high(iops: dict, targets: dict, said: str, new_drop: bool = False) -> list[dict]:
    """iops: eye -> this visit's number; targets: eye -> mmHg or None. "Glaucoma" alone is no word about the pressure: everybody with a target has it."""
    if not said.strip() or new_drop or _SPOKEN.search(said) or _changes(said):
        return []
    out = []
    for eye in ("OD", "OS"):
        n, t = iops.get(eye), targets.get(eye)
        if n is not None and n > (t + ABOVE if t is not None else PRESSURE):
            out.append(_line(f"{EYES[eye]}, pressure", f"{n:g}{f', target {t}' if t is not None else ''}. Nobody has mentioned it"))
    return out


# ---------- the way back ----------

# what brings a patient back: codes of the note or the problem list, and what was done today
COMES_BACK = re.compile(r"H40\.(?!0[03])|H42|H35\.32|H35\.35|H35\.81|E(?:08|09|10|11|13)\.3[1-5]|H34\.8|H34\.1|H20\.|H30\.|H44\.[01]|H16\.0|H33\.|H43\.1|H46|H47\.1|B00\.5|B02\.3")
TREATED = {"67028", "65855", "66761", "66821", "67105", "67145", "67210", "67228", "67220", "66982", "66984", "66987", "66988", "66989", "66991", "65222", "67108", "67113", "67036", "66170", "66180"}
# the physician has decided otherwise, or the patient goes somewhere else now
_ELSEWHERE = re.compile(r"\b(?:prn|as needed|only if|emergency (?:room|department)|hospital|admit|transfer\w*|hospice|university|(?-i:Dr\.? [A-Z])\w+|tonight|(?-i:ER|ED|OR)|operating room|surgery (?:today|tomorrow))\b", I)


def comes_back(codes: list[str], problems: list[str], done: list[str], plan: str | None, follow_up: str | None, ahead: bool) -> list[dict]:
    """ahead: a return is booked or due for this patient already. Whether the note holds one is asked of the function that signing books with, never guessed from words."""
    if ahead or returns.return_days(follow_up, plan) or _ELSEWHERE.search(f"{plan or ''}\n{follow_up or ''}"):
        return []
    if not (any(COMES_BACK.match(c) for c in [*codes, *problems]) or set(done) & TREATED):
        return []
    return [_line("Return visit", "none can be booked from this note, and none is on file")]


# ---------- what nobody has read ----------

KINDS = {"oct_macula": "OCT macula", "oct_nerve": "OCT optic nerve", "fundus_photo": "Fundus photos", "visual_field": "Visual field", "outside_report": "Outside report"}


def unread(rows: list[dict]) -> list[dict]:
    """rows: newest first."""
    out = [_line((r["title"] or r["description"] or KINDS.get(r["kind"], "Scan")) + ("" if r["title"] else _AND_EYE.get(r["eye"], "")), "not read by a doctor yet", r["on"]) for r in rows[:UNREAD]]
    if len(rows) > UNREAD:
        out.append(_line("Also not read", f"{len(rows) - UNREAD} more of this patient"))
    return out


def _unread(conn, pid) -> list[dict]:
    """The rule of GET /imaging/unread, for this patient; those of an open visit stand on that visit."""
    rows = conn.execute(
        "SELECT s.study_id, s.kind, s.eye, s.description, coalesce(v.date_of_service, s.created_at::date) AS on, t.title FROM imaging_studies s LEFT JOIN encounters v ON v.encounter_id = s.encounter_id "
        "LEFT JOIN tasks t ON t.report_study_id = s.study_id WHERE s.patient_id = %s AND (s.encounter_id IS NULL OR v.status IN ('signed', 'billed')) AND (s.read_outdated_at IS NOT NULL OR (s.read_revision IS NULL "
        "AND EXISTS (SELECT 1 FROM imaging_instances i WHERE i.study_id = s.study_id AND i.status = 'stored'))) ORDER BY s.created_at DESC", (pid,)).fetchall()
    return audit.read(conn, "imaging_studies", rows, "study_id")


def _line(about: str, file: str, on: dt.date | None = None) -> dict:
    from .listen import _fact      # listen.py asks this module
    return {**_fact(about, "", file, on), "kind": "leaving"}


def lines(conn, e, body, text: str, listed: list[dict], shared: bool) -> list[dict]:
    """body: listen.Heard with the note; text: the dictation behind it; listed: the chart's medicines. shared: two people had one chart, so whose scans and targets these are is not certain."""
    f, billing = body.findings, body.billing
    note = f.model_dump()
    services = [*billing.icd10_codes, *billing.procedures] if billing else []
    # all that was said, also after the note was made, and all that stands in the note
    said = "\n".join(x for x in [text, deid.mask(body.transcript, e["first_name"], e["last_name"], e["dob"]), *(v for v in note.values() if v), body.follow_up, *(o.title for o in body.orders), *(c.description for c in services)] if x)
    out = unseen(e["chief_complaint"], note, said)
    if shared:
        return out
    pid, visit = e["patient_id"], e["date_of_service"]
    tech = conn.execute("SELECT iop_od, iop_os FROM clinical_findings WHERE encounter_id = %s", (e["encounter_id"],)).fetchone() or {}
    iops = {eye: float(v) for eye in EYES if (v := tech.get(f"iop_{eye.lower()}")) is not None}
    if iops:
        now, takes = pressure.current(conn, pid), frozenset().union(*(pressure_change.lowers(r["name"]) for r in listed))
        out += high(iops, {k: now[k]["mmhg"] for k in now}, said, any(pressure_change.lowers(m.name) - takes and not cds.only_stops(m.sig) for m in body.medications))
    out += unread(_unread(conn, pid))
    if f.assessment_text or f.plan_text:
        ahead = conn.execute("SELECT EXISTS (SELECT 1 FROM recalls WHERE patient_id = %(p)s AND status = 'due' AND due_on > %(day)s::date + %(soon)s) OR EXISTS (SELECT 1 FROM appointments WHERE patient_id = %(p)s AND status = 'scheduled' "
                             "AND starts_at::date > %(day)s) AS yes", {"p": pid, "day": visit, "soon": SOON}).fetchone()["yes"]
        problems = [r["code"] for r in conn.execute("SELECT code FROM problems WHERE patient_id = %s AND status = 'active' AND code IS NOT NULL", (pid,))]
        out += comes_back([c.code for c in (billing.icd10_codes if billing else [])], problems, [c.code for c in (billing.procedures if billing else [])], f.plan_text, body.follow_up, ahead)
    return out
