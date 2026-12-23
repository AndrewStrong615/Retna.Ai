"""The assessment and the plan as they were spoken: "... macula flat both eyes, assessment, visually significant cataract. Plan, ..."

Why: speech has no full stop in front of a heading, so half of the spoken visits had no assessment. The physician typed it again, and no
diagnosis was offered because there was nothing to look one up for.

fill() after any provider: an EMPTY assessment or plan gets the words said behind its own heading, word for word, up to the next heading.

Rules:
- Pure and deterministic. A field that holds something is never touched and the transcript is never changed, so every check reads the raw words
  (a full stop put in front of the heading once hid wrong eyes from them).
- Without a spoken heading nothing is filled in. In the middle of a sentence the word counts as a heading only between two stops ("eyes,
  assessment, ..."). Talk about a plan ("the findings, assessment, plan, and risks were discussed"), last visit's, or a heading said twice
  with a correction leaves the field empty: the physician is asked for an assessment before signing.
- What the physician orders ends an assessment that no "plan" follows. It is not moved into the plan: coverage.py asks when it is lost.
"""
import re
from bisect import bisect_right

from . import coverage as cov, coverage_more, returns, said_findings, scribe_review as sr

I = re.I
_NAME = r"(?:(?P<a>assessment|impression)(?P<both>\s+and\s+plan)?|(?P<ab>a\s?/\s?p|a\s?&\s?p)|(?P<p>plan))\b(?!['’])"
_LEAD = r"(?:(?:and|so|now|then|my|the|our|final|today'?s)\s+)*"
_STOP = r"(?=(?P<stop>\s*(?:[:,.;]|[-–—]+(?=\s)|is\b(?:\s+to\b)?)\W*))"
AT_START = re.compile(rf"\W*{_LEAD}{_NAME}(?:{_STOP}|(?!\s+(?:and|of|b|was|were|had|has|from|at|last)\b))", I)
# "clam" is how the speech engine wrote "plan" behind an assessment; it means nothing else between two commas there
INSIDE = re.compile(rf"(?:[,;:]\s*{_LEAD}|\s(?:[-–—]+\s+)|(?<=\beyes)\s+|(?<=\b(?:od|os|ou))\s+|(?<=\.\d)\s+|(?<=\bcentered)\s+)(?:{_NAME}|(?P<clam>clam)\b){_STOP}", I)
OTHER = re.compile(r"\W*(?:(?:the|slit lamp|dilated|fundus|eye|past|medical|ocular|family|social) )*(?:exam(?:ination)?|slit lamp|fundus|hpi|history|chief complaint|subjective|objective|findings)\s*[:.]", I)
NOT_TODAY = re.compile(r"\W*(?:(?:from|at|on|in|per|the|her|his|their|a|an|for) )*(?:last|previous|prior|old|outside|earlier|referring|other|dr|doctor)\b", I)
IF = re.compile(r"\W*(?:if|unless|when|whether)\b", I)
NO_HEADING = re.compile(r"\W*(?:and|or|was|were|discussed|reviewed|made|as (?:above|before|discussed))\b", I)
ORDERED = re.compile(coverage_more.OPEN + r"(?:start|begin|stop|discontinue|hold|continue|resume|restart|use|take|add|increase|decrease|taper|switch|prescribe|refill|order|schedule|repeat|get|obtain|refer|send|"
                     r"return|follow[- ]?up|come back|back in|see (?:me|us|you|her|him|them)|re-?check|rtc)\b", I)
FOLLOW = re.compile(r"\b(?:return|follow[- ]?up|rtc|re-?check|see (?:her|him|them|you|me|back)|come back)\b", I)


def _headings(text: str, seen: bool = False) -> list[tuple[str, int, int, str]]:
    """(assessment | plan | both | other, where it starts, where its words begin, what its sentence said before it), in the order spoken. seen: an assessment came before this text."""
    out = []
    for a, z in sr.sentences(text):
        sent = text[a:z]
        if OTHER.match(sent):
            out.append(("other", a, a, ""))
            continue
        first = AT_START.match(sent)
        for m in filter(None, [first, *INSIDE.finditer(sent, first.end() if first else 0)]):
            if m.groupdict().get("clam") and not seen or IF.match(sent[:m.start()]):
                continue
            kind = "both" if m["both"] or m["ab"] else "assessment" if m["a"] else "plan"
            begin = a + m.end("stop") if m["stop"] else a             # "Plan continue latanoprost": the word belongs to what was said
            out.append((kind, a + m.start(), begin, sent[:m.start()]))
            seen = kind == "assessment"
    return out


def read(text: str, exam=()) -> dict[str, str]:
    """What was said behind each heading; a kind that is not sure is left out. exam: the quotes behind the exam findings, which are no plan."""
    heads, out, begun = _headings(text), {"assessment_text": [], "plan_text": []}, None
    exam, spans = {" ".join(sr.words(q)) for q in exam}, sr.sentences(text)
    for n, (kind, at, begin, before) in enumerate(heads):
        if kind == "other":
            continue
        end = heads[n + 1][1] if n + 1 < len(heads) else len(text)
        ahead = [text[a:z] for a, z in spans[:bisect_right(spans, at, key=lambda s: s[1])][-1:]]
        body = text[begin:end]
        if any(NOT_TODAY.match(x) and len(sr.words(x)) <= 6 for x in [before, *ahead]):
            return {}                                          # "Last visit. Assessment: ..."
        if not sr.words(body):
            if n + 1 < len(heads) and not re.search(r"[.:\n]", text[at:end]):
                return {}                                      # "assessment, plan, and risks": talk about them
            continue
        if NO_HEADING.match(body):
            continue
        begun = at if begun is None else begun
        parts: dict[str, list[str]] = {"assessment_text": [], "plan_text": []}
        into = "plan_text" if kind == "plan" else "assessment_text"
        for a, z in sr.sentences(body):
            s = body[a:z]
            if parts[into] and " ".join(sr.words(s)) in exam and said_findings.LABEL.match(s):
                continue                                       # "Cornea clear both eyes." said later: it stands in the exam
            if into == "assessment_text" and parts[into] and ORDERED.match(s):
                if kind == "assessment":
                    break
                into = "plan_text"
            parts[into].append(s)
        for k, said in parts.items():
            if said:
                out[k].append(" ".join(said).strip(" \t\n,;:.-–—"))
    twice = any(len(x) > 1 for x in out.values())
    if twice and sr.CORRECTION.search(text[begun:]):
        return {k: x[0] for k, x in out.items() if len(x) == 1}
    return {k: "\n".join(x) for k, x in out.items() if x}


def _return_only(follow_up: str, note: str, plan: str) -> str:
    """The return visit alone, when the note holds the other words of that sentence: the box held the whole plan. Else the words as they are."""
    m = FOLLOW.search(follow_up)
    if not m:
        return follow_up
    cut = max((x.end() for x in re.finditer(r"[,;.:]\s*|\b(?:and|then)\s+", follow_up[:m.start()])), default=0)
    head, rest = follow_up[:cut], follow_up[cut:]
    if heads := _headings(head, seen=True):
        head = head[heads[-1][2]:]
    held = " ".join(sr.words(note))
    if not cut or not returns.named_visits(rest, field=True) or " ".join(sr.words(rest)) not in " ".join(sr.words(plan)) \
            or any(" ".join(sr.words(c)) not in held for c in re.split(r"[,;.]\s", head)) or returns.return_days(rest, plan) != returns.return_days(follow_up, plan):
        return follow_up
    return rest


def fill(result, transcript: str) -> None:
    f = result.findings
    exam = [e.quote for e in result.evidence if e.field not in ("assessment_text", "plan_text")]
    for k, said in read(cov.physician_words(transcript), exam).items():
        if not (getattr(f, k) or "").strip():
            setattr(f, k, said)
    if result.follow_up and f.plan_text:
        result.follow_up = _return_only(result.follow_up, f"{f.assessment_text or ''} {f.plan_text}", f.plan_text)
