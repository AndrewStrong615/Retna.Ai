"""Mask identifiers in dictation before it leaves for the cloud LLM. Every reader of a dictation gets it from here, so this is also where "Chart," is taken off an instruction.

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
# earlier dictation holds the misspelled one) or on a chart that was joined into it. In place of "p.first_name, p.last_name" in a query on patients p.
NAMES = ", ".join(f"concat_ws(E'\\n', p.{n}, (SELECT string_agg(DISTINCT c.{n}, E'\\n') FROM former_identities c WHERE c.patient_id = p.patient_id)) AS {n}"
                  for n in ("first_name", "last_name"))


def names_then(conn, patient_id, at, encounter_id=None) -> tuple:
    """(first names, last names, birthday) for mask(), as they stood at a moment: a draft is compared with its dictation masked the way it was when the draft was made.
    Masked with a chart corrected since, "[PATIENT] Lopez" in a quote is no longer what the dictation says. A visit that has changed charts (join_charts.py) had the names of the chart it was on then."""
    joins = conn.execute("SELECT kept, other, first_name, last_name, dob, joined_at, undone_at, moved -> 'encounters' ? %(e)s AS visit FROM chart_joins "
                         "WHERE kept = %(p)s OR other = %(p)s OR moved -> 'encounters' ? %(e)s ORDER BY joined_at", {"p": patient_id, "e": str(encounter_id)}).fetchall()
    during = lambda j: j["joined_at"] <= at and (j["undone_at"] is None or at < j["undone_at"])      # noqa: E731
    mine = [j for j in joins if j["visit"]]
    chart = next((j["kept"] for j in mine if during(j)), next((j["other"] for j in mine if j["joined_at"] > at), patient_id))
    now = conn.execute("SELECT first_name, last_name, dob FROM patients WHERE patient_id = %s", (chart,)).fetchone() \
        or conn.execute("SELECT first_name, last_name, dob FROM chart_joins WHERE other = %s AND undone_at IS NULL", (chart,)).fetchone()      # joined into another one meanwhile
    rows = _corrected(conn, chart)
    then = next((r for r in rows if r["corrected_at"] > at), now)
    known = [then, *(r for r in rows if r["corrected_at"] <= at)]
    for j in joins:
        if j["kept"] == chart and during(j):
            known += [j, *(r for r in _corrected(conn, j["other"]) if r["corrected_at"] <= j["joined_at"])]
    return "\n".join(r["first_name"] for r in known), "\n".join(r["last_name"] for r in known), then["dob"]


def _corrected(conn, patient_id):
    return conn.execute("SELECT first_name, last_name, dob, corrected_at FROM patient_corrections WHERE patient_id = %s ORDER BY corrected_at", (patient_id,)).fetchall()


_BESIDE = r"[\s.-]+"


def _spellings(names: str) -> tuple[set[str], set[str]]:
    """Patterns for the whole names, and for the single words of the longer ones; with either apostrophe; an accent may be missing."""
    whole, parts = set(), set()
    for name in names.split("\n"):
        words = [w for w in re.split(r"[\s.,()/‐‑–-]+", unicodedata.normalize("NFC", name)) if w]
        plain = [w for w in words if w.lower() not in ("jr", "sr", "ii", "iii", "iv")]
        if max(map(len, words), default=0) < 2:      # "C.F.": two letters are also "counting fingers"
            continue
        for out, n in [(whole, " ".join(words)), (whole, " ".join(plain)), *((parts, w) for w in plain if len(w) > 2 and len(plain) > 1)]:
            if len(n) > 1:
                out.add("".join(_BESIDE if c == " " else "['’]" if c in "'’" else f"[{c}{base}]" if (base := unicodedata.normalize("NFD", c)[0]) != c else re.escape(c) for c in n))
    return whole, parts


# "Chart, order an OCT of the nerve, both eyes.": the first word speaks to the visit assistant (web/lib/assistant/ask.ts). It is no part of the instruction: "Chart, order an OCT" became the
# name of the order. Only in front of an instruction, at the beginning of a sentence; without a pause behind it, the instruction must go on like one ("Chart order an OCT", not "Chart order reviewed").
# What was done earlier is history and stays as it was said ("Chart: stop timolol 2022 because of asthma.", "Chart, order OCT was not done.").
_DO = (r"(?:order|refer|refill|renew|prescribe|start|begin|stop|discontinue|continue|resume|switch|change|increase|decrease|taper|schedule|book|see (?:her|him|them|the patient|patient|pt)|return|follow|recheck|repeat|get|obtain|do (?:an?|another)|send|"
       r"write|draft|prepare|letter|tell|ask(?! (?:her|him|them|the patient))|remind|call|have|let|give|bring|add|request|arrange|note)")
_ADDRESSED = re.compile(rf"(^|[.?!;\n]\s*)(?:(?:hey|ok|okay)[ ,]+)?charts?(?!\W*(?!\W|tell\b)(?:(?!\b(?:because|since|that|for)\b)[^.?!;,\n])*(?:\b(?:was|were|did|had|has been|stopped|started|missed|(?:19|20)\d\d)\b)|\s*[,.:]*\s*refer to [^?!;\n]{{0,40}}(?:[\'’]s (?:note|letter|report)))(?:\s*(?:[,.]+|:(?!\s*(?:start|begin|stop|discontinue|continue|resume|switch|change|increase|decrease|taper|refill|renew)\b))\s*(?=(?:(?:please|can you|could you|also|and|now|then)[ ,]+)*{_DO}\b)|\s+(?=(?:please )?{_DO} (?:an?|the|her|him|them|his|this|to|both|oct|visual|back)\b))(\w)", re.IGNORECASE)


# "Return in 7 weeks with Dr. Kim" is a time, no street. Only behind a visit or an order, and never where somebody lives
_IN_WEEKS = re.compile(r"\b(?:return|rtc|recheck|follow[- ]?up|see|back|book|schedule|appointment|visit|repeat|order|refer|oct|fields?|photos)\b(?:(?!\b(?:liv\w+|address|home|house|apt|apartment|moved|resid\w+|staying)\b)[^.?!;\n])*$", re.IGNORECASE)
_WEEKS = re.compile(r"\d{1,2} (?:more )?(?:days?|weeks?|wks?|months?|mos?|hours?|hrs?|years?|yrs?)\b", re.IGNORECASE)


def _address(m: re.Match) -> str:
    """Behind the weeks only a doctor's name, a CT scan or "okay to drive" makes it no street."""
    behind = m.string[m.end():]
    other = re.search(r"\bdr\.?$", m[0], re.IGNORECASE) and re.match(r"\.? [A-Z][a-z]+", behind) or re.search(r"\bct$", m[0], re.IGNORECASE) and re.match(r" (?:scans?|of|head|brain|orbits?|sinus\w*)\b", behind) or re.search(r" to drive\.?$", m[0], re.IGNORECASE)
    return m[0] if other and _WEEKS.match(m[0]) and _IN_WEEKS.search(m.string[:m.start()]) else "[ADDRESS]"


def mask(text: str, first_name: str = "", last_name: str = "", dob=None) -> str:
    out = _ADDRESSED.sub(lambda m: m[1] + m[2].upper(), unicodedata.normalize("NFC", text))
    for pat, tag in PATTERNS[:2]:  # e-mails/URLs first, before a name inside them is masked
        out = re.sub(pat, tag, out, flags=re.IGNORECASE)
    (first, first_parts), (last, last_parts) = _spellings(first_name), _spellings(last_name)
    longest = lambda s: sorted(s, key=lambda x: (-len(x), x))      # noqa: E731
    for name in longest(first | last):      # "Smith-Jones" before "Smith", or "-Jones" stays
        out = re.sub(rf"(?<!\w){name}(?!\w)", "[PATIENT]", out, flags=re.IGNORECASE)
    # One word of a longer name only where it can be nothing else: behind Mr. / Mrs., or beside the rest of the name. "Field-Moss" is no reason to
    # lose "visual field", nor is Ms. Garcia Lopez a reason to lose the name of Dr. Garcia.
    if parts := "|".join(longest(first_parts | last_parts)):
        out = re.sub(rf"(?<!\w)((?:[Mm](?:rs?|s)\b\.?|[Mm]iss)\s+)(?:{parts})(?!\w)", r"\1[PATIENT]", out)
        out = re.sub(rf"(?<!\w)(?<![Dd]r )(?<![Dd]r\. )(?<![Dd]octor )(?:{parts})(?=[ -]+\[PATIENT\])|(?<=\[PATIENT\])[ -]+(?:{parts})(?!\w)", lambda m: "" if m[0][0] in " -" else "[PATIENT]", out)
    out = re.sub(r"\[PATIENT\](?:[ -]+\[PATIENT\])+", "[PATIENT]", out)      # first and last name are one person, however many words were masked
    if dob:  # the exact DOB in the ways it is said or typed
        for form in dob_forms(dob):
            out = re.sub(r"\b" + re.escape(form) + r"\b", "[DOB]", out, flags=re.IGNORECASE)
    for pat, tag in PATTERNS[2:]:
        out = re.sub(pat, _address if tag == "[ADDRESS]" else tag, out, flags=re.IGNORECASE)
    return out
