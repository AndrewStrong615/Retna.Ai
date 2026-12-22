"""Spoken numbers -> digits ('twenty one' -> '21', 'one point five' -> '1.5', 'twenty forty' -> '20 40'), used to
compare transcripts (Whisper writes '20/40', the scripts say 'twenty forty') and to write ideal extractor values in
the form the service's grounding compares against. Small on purpose: 0-9999 and one decimal point."""
import re

ONES = {"zero": 0, "oh": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
        "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
        "seventeen": 17, "eighteen": 18, "nineteen": 19}
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
NUMBER_WORDS = set(ONES) | set(TENS) | {"hundred", "thousand", "point"}


def to_digits(text: str) -> str:
    toks = re.findall(r"[A-Za-z]+(?:'[a-z]+)?|\d+(?:\.\d+)?|[^\sA-Za-z\d]", text)
    out, i = [], 0
    while i < len(toks):
        w = toks[i].lower()
        if w == "point" and i + 1 < len(toks) and toks[i + 1].lower() in ONES and (not out or not out[-1][:1].isdigit()):
            out.append("0." + str(ONES[toks[i + 1].lower()]))
            i += 2
            continue
        if w in TENS or (w in ONES and w != "oh"):
            n = 0
            if w in TENS:
                n = TENS[w]
                if i + 1 < len(toks) and toks[i + 1].lower() in ONES and 0 < ONES[toks[i + 1].lower()] < 10:
                    n += ONES[toks[i + 1].lower()]
                    i += 1
            else:
                n = ONES[w]
            if i + 1 < len(toks) and toks[i + 1].lower() == "hundred":
                n *= 100
                i += 1
                if i + 1 < len(toks) and toks[i + 1].lower() in TENS:
                    n += TENS[toks[i + 1].lower()]
                    i += 1
                if i + 1 < len(toks) and toks[i + 1].lower() in ONES:
                    n += ONES[toks[i + 1].lower()]
                    i += 1
            s = str(n)
            if i + 2 < len(toks) and toks[i + 1].lower() == "point" and toks[i + 2].lower() in ONES:
                s += "." + str(ONES[toks[i + 2].lower()])
                i += 2
            out.append(s)
        else:
            out.append(toks[i])
        i += 1
    return " ".join(out)
