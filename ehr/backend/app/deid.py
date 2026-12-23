"""Mask identifiers in dictation before it leaves for the cloud LLM.

Removes the patient's own name and date of birth (we know them exactly), plus
pattern-based identifiers from the HIPAA Safe Harbor list that turn up in speech:
other dates, phone/fax numbers, e-mails, SSNs, long ID numbers, street addresses,
URLs and ages over 89. Pattern matching cannot catch everything (e.g. a relative's
name), so this is one layer; the LLM vendor still needs a BAA.
"""
import re
import unicodedata

MONTHS = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
PATTERNS = [
    (r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b", "[EMAIL]"),
    (r"\bhttps?://\S+", "[URL]"),
    (r"\b\d{3}-\d{2}-\d{4}\b", "[SSN]"),
    (r"(?:\+?1[\s.-]?)?\(?\b\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}\b", "[PHONE]"),
    (r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b", "[DATE]"),
    (r"\b\d{4}-\d{2}-\d{2}\b", "[DATE]"),
    (rf"\b{MONTHS}\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{4}}\b", "[DATE]"),
    (rf"\b\d{{1,2}}\s+{MONTHS}\s+\d{{4}}\b", "[DATE]"),
    (r"\b\d+\s+(?:[A-Z][a-z]+\s+){1,3}(?:street|st|avenue|ave|road|rd|drive|dr|lane|ln|blvd|way|court|ct)\b\.?",
     "[ADDRESS]"),
    (r"\b(?:9\d|1[0-4]\d)[\s-]?(?:year|yr)s?[\s-]?old\b", "[AGE 90+]"),
    (r"\b(?:MRN|member|policy|account|acct)\s*(?:id|number|no\.?|#)?\s*:?\s*[\w-]*\d[\w-]*", "[ID]"),
    (r"\b\d{7,}\b", "[ID]"),
]


MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
               "October", "November", "December"]


def _ordinal(d: int) -> str:
    return f"{d}{'th' if 11 <= d % 100 <= 13 else {1: 'st', 2: 'nd', 3: 'rd'}.get(d % 10, 'th')}"


def dob_forms(dob) -> set[str]:
    """Spellings of one date. Built by hand, not with strftime: "%-d" does not exist on Windows and "%B"
    follows the machine's locale, so the result would differ by operating system."""
    m, d, y = MONTH_NAMES[dob.month - 1], dob.day, dob.year
    forms = {dob.isoformat(), f"{dob.month}/{d}/{y}", f"{dob.month:02d}/{d:02d}/{y}", f"{dob.month}-{d}-{y}",
             f"{dob.month:02d}-{d:02d}-{y}", f"{dob.month}/{d}/{y % 100:02d}"}
    for day in {str(d), f"{d:02d}", _ordinal(d)}:
        for month in (m, m[:3], m[:3] + "."):
            forms |= {f"{month} {day}, {y}", f"{month} {day} {y}", f"{day} {month} {y}"}
    return forms


# A patient's names for mask(), one per line: the one on the chart and those it had before a correction (a maiden name is still said, and an
# earlier dictation holds the misspelled one). In place of "p.first_name, p.last_name" in a query on patients p.
NAMES = ", ".join(f"concat_ws(E'\\n', p.{n}, (SELECT string_agg(DISTINCT c.{n}, E'\\n') FROM patient_corrections c WHERE c.patient_id = p.patient_id)) AS {n}"
                  for n in ("first_name", "last_name"))


def names_then(conn, patient_id, at) -> tuple:
    """(first names, last names, birthday) for mask(), as they stood at a moment: a draft is compared with its dictation masked the way it was when the draft was made.
    Masked with a chart corrected since, "[PATIENT] Lopez" in a quote is no longer what the dictation says."""
    rows = conn.execute("SELECT first_name, last_name, dob, corrected_at FROM patient_corrections WHERE patient_id = %s ORDER BY corrected_at", (patient_id,)).fetchall()
    now = conn.execute("SELECT first_name, last_name, dob FROM patients WHERE patient_id = %s", (patient_id,)).fetchone()
    then = next((r for r in rows if r["corrected_at"] > at), now)
    known = [then, *(r for r in rows if r["corrected_at"] <= at)]
    return "\n".join(r["first_name"] for r in known), "\n".join(r["last_name"] for r in known), then["dob"]


def _spellings(names: str) -> set[str]:
    """Patterns for a name, for each part of a longer one ("Mrs. Garcia" of a Garcia Lopez), with either apostrophe and without its accents."""
    out = set()
    for name in names.split("\n"):
        words = [w for w in re.split(r"[^\w'’]+", name) if w]
        parts = [w for w in words if len(w) > 2 and w.lower() not in ("jr", "sr", "iii")] if len(words) > 1 else []
        for n in (" ".join(words), " ".join(w for w in words if w.lower() not in ("jr", "sr", "ii", "iii", "iv")), *parts):
            for x in (n, "".join(c for c in unicodedata.normalize("NFKD", n) if not unicodedata.combining(c))):
                if len(x) > 1:
                    out.add(re.sub(r"['’]", "['’]", re.escape(x).replace("\\ ", r"[\s.-]+")))
    return out


def mask(text: str, first_name: str = "", last_name: str = "", dob=None) -> str:
    out = text
    for pat, tag in PATTERNS[:2]:  # e-mails/URLs first, before a name inside them is masked
        out = re.sub(pat, tag, out, flags=re.IGNORECASE)
    for name in sorted(_spellings(first_name) | _spellings(last_name), key=lambda x: (-len(x), x)):      # "Smith-Jones" before "Smith", or "-Jones" stays
        out = re.sub(rf"\b{name}\b", "[PATIENT]", out, flags=re.IGNORECASE)
    if dob:  # the exact DOB in the ways it is said or typed
        for form in dob_forms(dob):
            out = re.sub(r"\b" + re.escape(form) + r"\b", "[DOB]", out, flags=re.IGNORECASE)
    for pat, tag in PATTERNS[2:]:
        out = re.sub(pat, tag, out, flags=re.IGNORECASE)
    return out
