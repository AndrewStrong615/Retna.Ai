"""Small, deterministic text helpers used by the scorer and the ScribeResult adapter (part of the scoring rules).

Nothing here calls the system under test or reuses its code: negation, frequency and interval parsing are written
independently so that the benchmark does not inherit the parser's blind spots."""
import re

NUM_WORDS = {"zero": 0, "one": 1, "a": 1, "an": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
             "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fourteen": 14, "sixteen": 16, "eighteen": 18,
             "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
             "hundred": 100, "couple": 2, "few": 3, "several": 3}


def norm(text: str) -> str:
    """Lower case, keep letters/digits and a few clinical symbols, single spaces."""
    t = (text or "").lower().replace("’", "'")
    t = re.sub(r"[^a-z0-9/+.%'-]+", " ", t)
    return " ".join(w for w in (w.strip(".'-") for w in t.split()) if w)


def has_term(text: str, term: str) -> bool:
    """Whole-word(ish) match of a reference term inside normalised text. A term ending in '*' is a prefix."""
    t = " " + norm(text) + " "
    if term.endswith("*"):
        return (" " + norm(term[:-1])) in t
    return (" " + norm(term) + " ") in t


def terms_match(text: str, groups: list[list[str]]) -> bool:
    """Every group needs at least one of its alternatives in the text (AND of ORs)."""
    return all(any(has_term(text, alt) for alt in grp) for grp in groups)


NEG_CUES = re.compile(r"\b(no|not|without|denies|denied|negative for|absent|free of|none|never|nor|neither|resolved|"
                      r"no evidence of|ruled out|isn'?t|aren'?t|doesn'?t|don'?t|didn'?t|hasn'?t|haven'?t|nothing)\b")


def negated_near(text: str, groups: list[list[str]]) -> bool | None:
    """Is the first matching term preceded by a negation cue in the same clause (within 6 words)?
    None when no term of the first group occurs at all."""
    t = norm(text)
    words = t.split()
    first = groups[0] if groups else []
    for i in range(len(words)):
        for alt in first:
            a = norm(alt.rstrip("*")).split()
            if not a:
                continue
            seg = words[i:i + len(a)]
            hit = seg == a if not alt.endswith("*") else (len(seg) == len(a) and all(s.startswith(x) for s, x in zip(seg, a)))
            if hit:
                window = " ".join(words[max(0, i - 6):i])
                window = re.split(r"\b(but|however|although|with)\b|[;,.]", window)[-1] if window else ""
                return bool(NEG_CUES.search(window or ""))
    return None


FREQ = [
    (r"\bq\.?i\.?d\b|four times (?:a|per|each) day|4 times (?:a|per) day|\bqid\b", 4),
    (r"\bt\.?i\.?d\b|three times (?:a|per|each) day|3 times (?:a|per) day", 3),
    (r"\bb\.?i\.?d\b|twice (?:a|per|each) day|two times (?:a|per) day|2 times (?:a|per) day|morning and (?:night|evening)", 2),
    (r"\bq\.?h\.?s\b|at bedtime|at night|nightly|every night|each night|before bed|in the evening|every evening", 1),
    (r"\bq\.?d\b|\bdaily\b|once (?:a|per|each) day|once daily|every morning|each morning|one time a day|1 time a day", 1),
    (r"every (?:hour|1 hour)|\bq1h\b|hourly", 16),
    (r"every two hours|every 2 hours|\bq2h\b", 8),
    (r"every (?:four|4) hours|\bq4h\b", 4),
    (r"every (?:six|6) hours|\bq6h\b", 4),
    (r"\bweekly\b|once a week", 1 / 7),
    (r"every (?:four|4) weeks|monthly|once a month", 1 / 28),
]


def frequency_per_day(sig: str) -> float | None:
    """Doses per day from a spoken or written sig, None when no frequency is stated."""
    s = (sig or "").lower()
    for rx, n in FREQ:
        if re.search(rx, s):
            return float(n)
    return None


UNIT_DAYS = {"day": 1, "week": 7, "month": 30, "year": 365}
INTERVAL = re.compile(r"\b(\d+(?:\.\d+)?|a|an|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|couple of|few)"
                      r"(?:\s*(?:to|-|or)\s*(\d+|two|three|four|five|six|eight|ten|twelve))?\s+"
                      r"(day|week|month|year)s?\b|\b(annual(?:ly)?|yearly|tomorrow|next week)\b", re.I)


def _n(tok: str) -> float:
    tok = tok.lower().replace(" of", "")
    return float(tok) if re.match(r"\d", tok) else float(NUM_WORDS.get(tok, 1))


def interval_days(text: str) -> tuple[float, float] | None:
    """(low, high) days of the LAST return interval named in the text ('4 to 6 weeks' -> (28, 42)); None if none."""
    found = list(INTERVAL.finditer(text or ""))
    if not found:
        return None
    m = found[-1]
    if m.group(4):
        w = m.group(4).lower()
        d = 365 if w.startswith(("annual", "year")) else 1 if w == "tomorrow" else 7
        return (d, d)
    lo = _n(m.group(1)) * UNIT_DAYS[m.group(3).lower()]
    hi = _n(m.group(2)) * UNIT_DAYS[m.group(3).lower()] if m.group(2) else lo
    return (lo, hi)


EYE_WORDS = [("OU", r"\b(ou|both eyes|each eye|both sides|bilateral(?:ly)?)\b"), ("OD", r"\b(od|right)\b"), ("OS", r"\b(os|left)\b")]


def eye_in(text: str) -> str | None:
    t = norm(text)
    found = [e for e, rx in EYE_WORDS if re.search(rx, t)]
    if "OU" in found or ("OD" in found and "OS" in found):
        return "OU"
    return found[0] if found else None
