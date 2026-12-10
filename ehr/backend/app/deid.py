"""Mask identifiers in dictation before it leaves for the cloud LLM.

Removes the patient's own name and date of birth (we know them exactly), plus
pattern-based identifiers from the HIPAA Safe Harbor list that turn up in speech:
other dates, phone/fax numbers, e-mails, SSNs, long ID numbers, street addresses,
URLs and ages over 89. Pattern matching cannot catch everything (e.g. a relative's
name), so this is one layer; the LLM vendor still needs a BAA.
"""
import re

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


def mask(text: str, first_name: str = "", last_name: str = "", dob=None) -> str:
    out = text
    for pat, tag in PATTERNS[:2]:  # e-mails/URLs first, before a name inside them is masked
        out = re.sub(pat, tag, out, flags=re.IGNORECASE)
    for name, tag in ((first_name, "[PATIENT]"), (last_name, "[PATIENT]")):
        if name and len(name) > 1:
            out = re.sub(rf"\b{re.escape(name)}\b", tag, out, flags=re.IGNORECASE)
    if dob:  # the exact DOB in the ways it is said or typed
        for form in {dob.isoformat(), f"{dob.month}/{dob.day}/{dob.year}",
                     f"{dob.month:02d}/{dob.day:02d}/{dob.year}", dob.strftime("%B %d, %Y"),
                     dob.strftime("%B %-d, %Y"), dob.strftime("%B %-d %Y")}:
            out = re.sub(re.escape(form), "[DOB]", out, flags=re.IGNORECASE)
    for pat, tag in PATTERNS[2:]:
        out = re.sub(pat, tag, out, flags=re.IGNORECASE)
    return out
