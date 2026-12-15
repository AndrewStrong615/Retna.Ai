"""Evaluator-side text rules. Deliberately independent of the scribe's own _norm/_side/HEDGE/SYNONYMS: the scorer must
not use the system under test as its source of truth (brief section 4, layer 2)."""
import re

NEGATORS = {"no", "not", "without", "denies", "denied", "absent", "negative", "none", "nil"}
HEDGE_WORDS = {"possible", "possibly", "probable", "probably", "maybe", "likely", "questionable", "suspect", "suspected",
               "uncertain", "unclear", "versus", "vs", "perhaps", "suggestive"}
HEDGE_PHRASES = [("cannot", "rule", "out"), ("rule", "out"), ("r", "o"), ("i", "think"), ("not", "sure"), ("i", "believe")]
NORMAL_WORDS = {"normal", "unremarkable", "healthy", "wnl", "clear", "quiet", "intact", "benign", "unchanged"}
RIGHT, LEFT, BOTH = {"od", "right"}, {"os", "left"}, {"ou", "both", "bilateral", "bilaterally"}

_TOK = re.compile(r"\d+(?:[./]\d+)+|\d+|[a-z]+")


def tokens(s: str) -> list[str]:
    """Lower-case word/number tokens. '16.5' and '20/40' stay whole; '2+' becomes '2 plus'; '116' is never '16'."""
    s = (s or "").lower().replace("%", " percent ")
    s = re.sub(r"(\d)\s*\+", r"\1 plus ", s)
    return _TOK.findall(s)


def find_phrase(hay: list[str], needle: list[str], start: int = 0) -> int:
    """Index of the first contiguous token match of needle in hay, else -1 (whole tokens only)."""
    n = len(needle)
    if n == 0:
        return -1
    for i in range(start, len(hay) - n + 1):
        if hay[i:i + n] == needle:
            return i
    return -1


def match_accept(value: str, accept: list[str]):
    """(index, length) of the first accept phrase found in value as whole tokens, else None."""
    hay, starts = tokens_clauses(value)
    for a in accept:
        t = tokens(a)
        i = find_phrase(hay, t)
        if i >= 0:
            return i, len(t), hay, starts
    return None


def tokens_clauses(s: str):
    """(tokens, clause_start) where clause_start[k] is the index of the first token of token k's clause (clauses end at , ; . : or a dash)."""
    toks, starts = [], []
    for clause in re.split(r"[,;:\u2014]|\.(?=\s|$)|\s-\s", s or ""):
        t = tokens(clause)
        starts += [len(toks)] * len(t)
        toks += t
    return toks, starts


def polarity_at(hay: list[str], i: int, n: int, starts: list[int] | None = None) -> str:
    """'neg' if a negator sits inside the matched phrase or within 3 tokens before it IN THE SAME CLAUSE, else 'pos'.
    ('no, make that 0.6' is a spoken correction, not a negation of 0.6.)"""
    lo = max(0, i - 3)
    if starts and starts[i] == starts[i + n - 1]:
        lo = max(lo, starts[i])
    return "neg" if any(t in NEGATORS for t in hay[lo:i + n]) else "pos"


def has_hedge(value: str) -> bool:
    if "?" in (value or ""):
        return True
    t = tokens(value)
    if any(w in HEDGE_WORDS for w in t):
        return True
    return any(find_phrase(t, list(p)) >= 0 for p in HEDGE_PHRASES)


def is_normal_claim(value: str) -> bool:
    return any(w in NORMAL_WORDS for w in tokens(value))


def sides(s: str) -> set[str]:
    """Which eyes a span of words names: subset of {'R','L','B'}."""
    t = set(tokens(s))
    out = set()
    if t & RIGHT: out.add("R")
    if t & LEFT: out.add("L")
    if t & BOTH: out.add("B")
    return out


def locate(text: str, quote: str) -> list[tuple[int, int]]:
    """All character spans of quote in text, ignoring case and whitespace differences (not words)."""
    q = [re.escape(w) for w in (quote or "").split()]
    if not q:
        return []
    return [m.span() for m in re.finditer(r"\s+".join(q), text, re.IGNORECASE)]


def overlaps(a, b) -> bool:
    return a[0] < b[1] and b[0] < a[1]
