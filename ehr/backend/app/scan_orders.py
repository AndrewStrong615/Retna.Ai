"""Orders for a scan: is one done by the scan just filed, and is one for the next visit really late? (cycle 6)

"Visual field at next visit" was overdue after 14 days with the next visit in 4 months, and once the field was filed the technician still had
to close the order, which gave the physician a second thing to read. settle() closes the order when the scan is stored, and opens it again when
that scan is taken off the chart.

This is the list that catches lost work, so both rules hold for whole titles made of known words only. Everything else (two tests in one
title, a 10-2 field, no eye, an urgent order, a scan of the ordering day or of an unknown day, a confirmed name mismatch) stays as it was: open,
and overlooked after 14 days."""
import re

from . import returns

I = re.I
_EYE = re.compile(r"\b(?:(?:in|of|for) )?(?:(?:the )?(right|left)(?: eye)?|(both)(?: eyes)?|(od)|(os)|(ou))\b", I)
_VERB = re.compile(r"^(?:please )?(?:order|repeat|get|obtain|schedule|perform|do) ", I)
_NEXT = re.compile(r" (?:(?:at|on|for|with) )?(?:(?:the|her|his|their|your) )?next (?:(?:follow[- ]?up|return|office|clinic) )?(?:visit|appointment|appt)$", I)
_IN = re.compile(r" in (\d+ (?:week|wk|month|mo|year|yr)s?)$", I)
_TESTS = {kind: re.compile(rx, I) for kind, rx in {
    "visual_field": r"(?:24-2 )?(?:(?:humphrey|automated|threshold) )?(?:visual )?fields?(?: test(?:s|ing)?)?(?: 24-2)?|(?:24-2 )?(?:hvf|humphrey)(?: 24-2)?",
    "oct_macula": r"oct (?:scan )?(?:of (?:the )?)?macula|macular? oct",
    "oct_nerve": r"oct (?:scan )?(?:of (?:the )?)?(?:rnfl|(?:optic )?(?:nerves?|discs?)(?: rnfl)?)|(?:rnfl|(?:optic )?(?:nerve|disc)) oct",
    "fundus_photo": r"(?:colou?r )?fundus (?:photos?|photographs?|photography)"}.items()}
# tests done in the clinic while the patient is there: not a blood test or an MRI, which are wanted BEFORE the next visit
_OFFICE = frozenset("oct scan scans macula macular optic nerve nerves disc discs rnfl gcc visual field fields test tests testing hvf humphrey automated threshold 24-2 10-2 30-2 fundus photo photos photography photographs "
                    "color colour autofluorescence faf dilate dilated dilation exam gonioscopy pachymetry topography refraction pressure iop check and with of the repeat".split())
KINDS = {"visual_field": "Visual field", "oct_macula": "OCT macula", "oct_nerve": "OCT nerve", "fundus_photo": "Fundus photo"}
CLOSED = "Closed by the system, scan filed: "


def _read(title: str) -> tuple[str, set[str], str]:
    """(the title without its eye and time, the eyes it names, the time)"""
    t = " ".join(re.sub(r"[,()]", " ", returns._digits(title)).strip(" .").split())
    eyes = {"OD" if (m[1] or "").lower() == "right" or m[3] else "OU" if m[2] or m[5] else "OS" for m in _EYE.finditer(t)}
    t = " ".join(_EYE.sub(" ", t).split())
    when = _NEXT.search(t) or _IN.search(t)
    return _VERB.sub("", t[:when.start()] if when else t), eyes, when[0].strip() if when else ""


def at_next_visit(title: str) -> bool:
    """'Visual field at next visit': wanted at that visit, so not late before it."""
    test, _, when = _read(title)
    words = test.lower().split()
    return bool(words) and bool(_NEXT.search(" " + when)) and all(w in _OFFICE for w in words)


def scan_of(title: str, eye: str | None) -> tuple[str, set[str], int] | None:
    """(kind of study, eyes, days from the order before which a scan is another one) of an order for exactly one kind of scan; else None."""
    test, eyes, when = _read(title)
    kind = next((k for k, rx in _TESTS.items() if rx.fullmatch(test)), None)
    if not kind or eye not in ("OD", "OS", "OU") or eyes - {eye}:
        return None
    m = _IN.search(" " + when)
    days = returns._days(m[1]) if m else 0
    return kind, {"OD", "OS"} if eye == "OU" else {eye}, max(1, days - days // 4)      # "in 6 months" is not the scan of next week


def settle(conn, patient_id, by) -> None:
    """After an image of this patient was stored, replaced or removed: close the open orders whose scan is now on file for every eye they name,
    and open again those closed here whose scan is gone. The scan itself is what the physician reads, so no task is made for it."""
    rows = conn.execute("SELECT t.task_id, t.title, t.eye, o.date_of_service AS ordered FROM tasks t JOIN encounters o USING (encounter_id, clinic_id) "
                        "WHERE t.patient_id = %s AND t.kind = 'order' AND NOT t.urgent AND t.report_study_id IS NULL "
                        "AND (t.status = 'open' OR t.status = 'done' AND starts_with(t.resolution, %s))", (patient_id, CLOSED)).fetchall()
    for t in sorted(rows, key=lambda t: (t["title"], t["task_id"])):      # one order of locks, as signing has
        want = scan_of(t["title"], t["eye"])
        if not want:
            continue
        kind, eyes, after = want
        # the order first, then the scans: of two eyes stored at the same moment the second one sees the first
        now = conn.execute("SELECT status, resolution FROM tasks WHERE task_id = %s FOR UPDATE", (t["task_id"],)).fetchone()
        if now["status"] != "open" and not (now["status"] == "done" and (now["resolution"] or "").startswith(CLOSED)):
            continue
        # the earliest day anything says it was taken; a scan with neither a date nor a visit proves nothing
        found = conn.execute(
            "SELECT i.laterality, max(least(s.study_local::date, s.study_at::date, v.date_of_service, s.created_at::date)) AS day FROM imaging_instances i "
            "JOIN imaging_studies s USING (study_id, clinic_id) LEFT JOIN encounters v ON v.encounter_id = s.encounter_id WHERE s.patient_id = %s AND s.kind = %s "
            "AND i.status = 'stored' AND i.identity_check <> 'mismatch_confirmed' AND coalesce(s.study_local::date, s.study_at::date, v.date_of_service) IS NOT NULL "
            "AND least(s.study_local::date, s.study_at::date, v.date_of_service, s.created_at::date) >= %s + %s GROUP BY 1", (patient_id, kind, t["ordered"], after)).fetchall()
        have = set().union(*({"OD", "OS"} if f["laterality"] == "OU" else {f["laterality"]} for f in found))
        if eyes <= have and now["status"] == "open":
            conn.execute("UPDATE tasks SET status = 'done', done_at = now(), done_by = %s, resolution = %s WHERE task_id = %s",
                         (by, f"{CLOSED}{KINDS[kind]} {t['eye']} of {max(f['day'] for f in found)}", t["task_id"]))
            conn.execute("UPDATE tasks SET status = 'done', done_at = now(), done_by = %s, resolution = 'out of date: the scan was filed' WHERE status = 'open' AND role = 'provider' "
                         "AND kind = 'clinical' AND title = %s AND patient_id = %s AND eye IS NOT DISTINCT FROM %s", (by, f"Still waiting: {t['title']}"[:300], patient_id, t["eye"]))
        elif not eyes <= have and now["status"] == "done":
            conn.execute("UPDATE tasks SET status = 'open', done_at = NULL, done_by = NULL, resolution = NULL, due_on = current_date, "
                         "detail = concat_ws(E'\\n', detail, current_date || ' the scan was removed from the chart: take it again') WHERE task_id = %s", (t["task_id"],))
