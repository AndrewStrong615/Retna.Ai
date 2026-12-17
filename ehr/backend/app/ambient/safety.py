"""Clinical event safety: did a procedure really happen, was a study really read?

Shared by the simulated extractor (rules.py), the provider grounding check (grounding.py) and billing eligibility
(reconcile.py), so all three apply the SAME conservative rule:

    a procedure is "completed" only with an affirmative completion cue in its own clause and NO negation, refusal,
    cancellation, deferral, condition, hypothetical or future wording around it;
    an imaging study is "interpreted" only when a result is stated and the clause is not conditional, hypothetical,
    negated (study not done), planned or a question.

Everything is per CLAUSE, so "We injected the right eye today, but not the left" or "We injected the right eye, and if
the left gets worse we will inject it too" are judged eye by eye. A leading condition clause ("If the OCT is worse,
we'll inject") makes the clause after it conditional.

This is wording, not understanding: it errs toward "not completed / not interpreted". The cost of a miss is a
procedure the physician adds by hand; the cost of the opposite error is a false claim.
"""
import re

from . import lexicon as L

I = re.I
CLAUSE_SEP = re.compile(r";\s*|,\s*|\s+(?:but|while|whereas|although|though|however|except)\s+|\s+and\s+(?=(?:then\s+)?(?:we|i|you|he|she|they|if|unless|the|it)\b)", I)
CONDITION_LEAD = re.compile(r"^\s*(?:and\s+|but\s+|so\s+|then\s+)?(?:if|unless|in case|should (?:the|it|that|there|she|he|you)|"
                            r"whether|depending on|once|when(?:ever)? (?:the|it|she|he|you))\b", I)
CONDITIONAL = re.compile(r"\b(if|unless|in case|whether|depending on|provided that|assuming|as long as|only when)\b", I)
SPECULATIVE = re.compile(r"\b(may|might|could|would|should|consider(?:ing)?|possibl[ey]|perhaps|maybe|option|options|potentially|"
                         r"we'?ll see|let'?s see|hopefully|talk(?:ed)? about|discuss(?:ed|ing)?|thinking about|think about)\b", I)
FUTURE = re.compile(r"\b(will|going to|gonna|plan(?:ning)? to|schedule|next (?:time|visit|week|month)|tomorrow|later|"
                    r"we(?:'| wi)ll|i(?:'| wi)ll|let'?s|i'?d like to|we need to|needs? to)\b", I)
NOT_DONE = re.compile(r"\b(no|not|didn'?t|did not|don'?t|do not|won'?t|wasn'?t|weren'?t|isn'?t|aren'?t|haven'?t|hasn'?t|never|"
                      r"without|declined?|refused?|refusing|cancel(?:l)?ed|cancel|defer(?:red|ring)?|postpone[ds]?|"
                      r"hold(?:ing)? off|held off|holding|skip(?:ped|ping)?|reschedul\w*|unable to|couldn'?t|could not)\b", I)
HISTORY = re.compile(L.HIST.pattern + r"|\b(last (?:time|visit|month|year|week)|previous(?:ly)?|before|in (?:january|february|march|april|"
                     r"may|june|july|august|september|october|november|december))\b", I)
BENIGN_NEG = re.compile(r"\b(?:no|without|not any|didn'?t have any|did not have any)\s+(?:\w+\s+){0,2}?(?:complications?|problems?|issues?|"
                        r"trouble|difficult\w*|pain|bleeding|events?|concerns?|discomfort)\b", I)
STUDY_NOT_DONE = re.compile(r"\b(?:no|not|didn'?t|did not|couldn'?t|could not|unable to|declined|refused|deferred|skipped|without|"
                            r"won'?t|wasn'?t)\s+(?:(?:get|got|do|did|obtain|perform|performed|take|have|had|an?|the|any|repeat|new|"
                            r"do an?|be)\s+){0,3}$", I)
TODAY = re.compile(r"\b(today|this morning|this afternoon|just now|now)\b", I)


def clauses(text: str, a: int = 0, b: int | None = None) -> list[tuple[int, int]]:
    b = len(text) if b is None else b
    out, start = [], a
    for m in CLAUSE_SEP.finditer(text, a, b):
        if m.start() > start:
            out.append((start, m.start()))
        start = m.end()
    if start < b:
        out.append((start, b))
    return [(x, y) for x, y in out if text[x:y].strip()]


def sentence_span(text: str, a: int, b: int) -> tuple[int, int]:
    """The sentence of `text` that holds [a, b)."""
    lo = max(text.rfind(c, 0, a) for c in ".!?;") + 1
    his = [i for i in (text.find(c, b) for c in ".!?;") if i >= 0]
    return lo, (min(his) + 1 if his else len(text))


def clause_span(text: str, a: int, b: int) -> tuple[int, int]:
    """The clause(s) covering [a, b), plus a leading condition clause just before them ("If X, <clause>")."""
    sa, sb = sentence_span(text, a, b)
    cl = clauses(text, sa, sb)
    idx = [i for i, (x, y) in enumerate(cl) if x < b and y > a]
    if not idx:
        return a, b
    first, last = idx[0], idx[-1]
    prev = text[cl[first - 1][0]:cl[first - 1][1]] if first > 0 else ""
    # a bare condition ("If the OCT is worse, we'll inject") governs the clause after it; a condition clause with an
    # action of its own ("if the left eye leaks we may inject it") is self-contained
    if prev and CONDITION_LEAD.search(prev) and not any(r.search(prev) for _, r in L.PROC_RE):
        first -= 1
    return min(cl[first][0], a), max(cl[last][1], b)


def clause_context(text: str, a: int, b: int) -> str:
    x, y = clause_span(text, a, b)
    return text[x:y]


def conditional(ctx: str) -> bool:
    return bool(CONDITIONAL.search(ctx) or CONDITION_LEAD.search(ctx))


def not_done(ctx: str) -> bool:
    return bool(NOT_DONE.search(BENIGN_NEG.sub(" ", ctx)))


def procedure_status(ctx: str) -> tuple[str, str, str | None] | None:
    """(temporality, certainty, note) for a clause that names a procedure, or None when its time is unclear.
    Order matters: refusal/negation and conditions are checked before any completion word."""
    if not_done(ctx):
        m = NOT_DONE.search(BENIGN_NEG.sub(" ", ctx))
        word = m.group(0).lower()
        reason = ("deferred" if re.match(r"defer|postpon|reschedul|hold|held", word) else
                  "declined" if re.match(r"declin|refus", word) else "canceled" if word.startswith("cancel") else "not performed")
        return "current", "negated", reason
    if conditional(ctx):
        return "hypothetical", "asserted", "conditional"
    if HISTORY.search(ctx) and not TODAY.search(ctx):
        return "historical", "asserted", None
    if SPECULATIVE.search(ctx):
        return "hypothetical", "asserted", "discussed, not decided"
    if L.COMPLETED.search(ctx) and not FUTURE.search(ctx):
        return "completed", "asserted", None
    if FUTURE.search(ctx) or L.PLANNED.search(ctx):
        return "planned", "asserted", None
    return None


def completion_supported(ctx: str) -> bool:
    """Billing gate: the words themselves must say the procedure was done."""
    st = procedure_status(ctx)
    return st is not None and st[0] == "completed" and st[1] == "asserted"


def interpretation_supported(ctx: str) -> bool:
    """Billing gate: a study's result is stated, today, unconditionally, and the study was done."""
    m = L.IMAGING.search(ctx)
    if not m or ctx.rstrip().endswith("?"):
        return False
    if conditional(ctx) or SPECULATIVE.search(ctx) or FUTURE.search(ctx) or L.ORDER_CUE.search(ctx):
        return False
    if STUDY_NOT_DONE.search(ctx[:m.start()]) or re.search(r"\b(not|wasn'?t|weren'?t|couldn'?t|could not|unable)\b[^.]{0,25}\b(done|obtained|"
                                                      r"performed|done today|available|get|take)\b", ctx, I):
        return False
    return bool(L.INTERPRET.search(ctx[m.end():]))
