"""Required clinical text (imaging reads, no-image resolution reasons, removal reasons) must say something.

`required_text(lo, hi)` is a pydantic type: the value is trimmed first, then its length is checked, and the trimmed
value is what the route receives (and stores). Trimmed at both ends: every Unicode whitespace character (what Python's
str.isspace() calls whitespace: spaces, tabs, line breaks, no-break and em/ideographic spaces, line/paragraph
separators...) and the invisible zero-width space / word joiner / byte-order mark. Inside the text nothing changes:
line breaks, double spaces, punctuation and any script are kept as written.

The database checks the same thing with the same character list (migration 014, `imaging_text_ok`), so a direct write
cannot store blank or untrimmed text either. Keep EDGE and the SQL list in step (tests/test_imaging_text.py checks).
"""
import sys
from typing import Annotated

from pydantic import AfterValidator

# every code point Python treats as whitespace, plus zero-width characters that show nothing
EDGE = "".join(chr(c) for c in range(sys.maxunicode + 1) if chr(c).isspace()) + "​⁠﻿"


def trim(value: str) -> str:
    return value.strip(EDGE)


def required_text(lo: int, hi: int):
    def check(value: str) -> str:
        value = trim(value)
        if "\0" in value:
            raise ValueError("contains a character that cannot be stored")   # PostgreSQL text has no NUL
        if not value:
            raise ValueError("is empty or only whitespace: write the text itself")
        if len(value) < lo:
            raise ValueError(f"needs at least {lo} characters besides surrounding whitespace")
        if len(value) > hi:
            raise ValueError(f"is longer than {hi} characters")
        return value
    return Annotated[str, AfterValidator(check)]
