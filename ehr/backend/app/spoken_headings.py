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
- An assessment or plan of another doctor, a relative or another day (NOT_TODAY, in the words before the heading) is passed over, with its plan.
- Orders that end an assessment without a "plan" are left out of it and not moved into the plan: coverage.py asks when one is lost. Orders in
  the middle stay, so a problem list keeps every problem.
- No list of words knows every way to retell an old visit, so the order decides too: today's exam comes before today's assessment. When exam
  findings follow it, nothing is filled in.
- Never the assessment without the plan that was said after it: nobody would notice. Then neither.
"""
import re

from . import coverage as cov, coverage_more, returns, said_findings, scribe_review as sr

I = re.I
_NAME = r"(?:(?P<a>assessment|impression)(?P<both>(?:\s+(?:and|slash)\s+|\s*[/&]\s*|\s+)plan)?|(?P<ab>a\s?/\s?p|a\s?&\s?p)|(?P<p>plan))\b(?!['’])"
_LEAD = r"(?:(?:and|so|now|then|my|the|our|final|today'?s)\s+)*"
_STOP = r"(?=(?P<stop>\s*(?:[:,.;]|[-–—]+(?=\s)|is\b(?:\s+to\b)?)\W*))"
AT_START = re.compile(rf"\W*{_LEAD}{_NAME}(?:{_STOP}|(?!\s+(?:and|of|b|was|were|had|has|from|at|last)\b))", I)
# "clam" is how the speech engine wrote "plan" behind an assessment; it means nothing else between two commas there
INSIDE = re.compile(rf"(?:[,;:]\s*{_LEAD}|\s(?:[-–—]+\s+)|(?<=\beyes)\s+|(?<=\b(?:od|os|ou))\s+|(?<=\.\d)\s+|(?<=\bcentered)\s+|\sand (?:my|the|our) (?=plan is\b))(?:{_NAME}|(?P<clam>clam)\b){_STOP}", I)
OTHER = re.compile(r"\W*(?:(?:the|slit lamp|dilated|fundus|eye|past|medical|ocular|family|social|chief|current) )*(?:(?:exam(?:ination)?|slit lamp|fundus|hpi|subjective|objective|findings)\s*[:.]|"
                   r"(?:history|complaint|medications|allergies)\s*[:.,]|next patient\b)", I)
# whose or which day's: the last words before the heading introduce somebody else's or an older one. A mere mention ("MRI normal.", "Referred by Dr. Patel.") does not
_WHO = r"(?:dr\b\.? \w+|(?:\w+ )?doctor|resident|optometr\w+|ophthalmolog\w+|neurolog\w+|pcp|er|emergency(?: room)?|urgent care|hospital)(?:'s)?"
_ALONE = r"(?:^|[.;\n]\W*)"                                # it opens its sentence
NOT_TODAY = re.compile(r"(?<!of )(?<!to )\b(?:notes?|letter|reports?|summary|records?)\b(?! (?:to|sent)\b)|\b(?:outside|er|hospital) records\b|"
                       rf"\b{_WHO} (?:saw|examined|evaluated) (?:her|him|them)\b|"
                       rf"\b(?:seen|told|treated|evaluated|diagnosed) (?:in|at|by|with) (?:(?:the|her|his|their|an|a|another|other) )*{_WHO}|\bin (?:the )?(?:er|emergency room|hospital)\W*$|"
                       r"\b(?:wrote|says|said|reads)\W*$|\bis (?:also )?my patient\W*$|\bfamily history(?:\W+\w+)?\W*$|"
                       rf"{_ALONE}(?:(?:at|on|from|the|her|his) )*(?:last|previous|prior) (?:time|visit|exam)\b(?!.*\b(?:today|now)\b)|"
                       rf"{_ALONE}(?:yesterday|previously|earlier|last|previous|(?:in|from) \w+|(?:\w+ )?\w+ (?:day|week|month|year)s? ago)\W*$", I)
SCANNED = re.compile(r"\b(?:mri|ct|radiology|x-?ray|path(?:ology)?)\b", I)                         # "The MRI came back. Impression, ..."
OWNED = re.compile(r"\b(?:assessment|impression|diagnosis)\b", I)
_SEEN = rf"(?:{said_findings.PART}|vision|acuity)"
EXAMINED = re.compile(rf"(?:[.;,\n]\s*|\btoday (?:the )?|\bnow )(?:(?:on|in|the|and|both|right|left|today|now) )*{_SEEN}\b[^.;,\n]{{0,40}}?\b(?:clear|flat|normal|quiet|sharp|full|attached|intact|unremarkable|white|pink|round|reactive|deep|swollen|dendrite|"
                      rf"drusen|trace|\d+)\b|\b(?:today|now) (?:(?:the|her|his) )?(?:{_SEEN}|pressures?|iop)\b|\b(?:pressures?|iop)(?: (?:is|was|today|now|both eyes|right eye|left eye|od|os|ou))* \d+\b(?! (?:hour|day|week|month|minute|after|later))", I)
EYE = re.compile(rf"(?:{_ALONE}|,\s*)(?:(?:right|left) eye|od|os)\W*$", I)
TEST = re.compile(r"\b(?:oct|octa|fields?|b-?scan|angiogra\w+|photos?|topograph\w*|biopsy)\b", I)      # "OCT today, impression, fluid. ... Assessment, ...": the test's result
NEXT = re.compile(r"\W*next patient\b", I)
IF = re.compile(r"\W*(?:if|unless|when|whether)\b", I)
NO_HEADING = re.compile(r"\W*(?:and|or|was|were|planning and|all (?:confirmed|reviewed|discussed)|as we)\b", I)
SAME = re.compile(r"\W*(?:(?:as|see) (?:above|before)|(?:the )?same|unchanged)\W*(?:$|[.\n])", I)          # no assessment of its own
LISTED = re.compile(r"\b(?:(?:discussed|reviewed|explained|went over) (?:(?:the|her|his) )?(?:assessment|diagnosis|findings)|site|insurance)\W*$", I)      # "discussed the diagnosis, plan, alternatives": talk about a plan
AGAIN = re.compile(sr.CORRECTION.pattern + r"|\b(?:(?:strike|delete|ignore|cancel|forget|change|redo|erase) that|disregard|start (?:again|over)|redo|never ?mind|misspoke|oops|whoops|wrong|changed (?:her|his|their|my) mind)\b", I)
ITEM = re.compile(r"\W*(?:(?:number|problem) \w+|\d+[.)]?)(?=\W|$)", I)                     # "2. ERM OD": the next problem of an "assessment and plan"
FILLER = re.compile(r"(?:[.,;]\s*(?:okay|ok|uh|um|all ?right|and))+\W*$", I)
STATED = re.compile(r"\W*\w+ of\b|.*\b(?:was|were|is|has|have|had|showed|shows|going)\b", I)      # "Repeat field was worse.", "Return of fluid": no order
ORDERED = re.compile(coverage_more.OPEN + r"(?:start|begin|stop|discontinue|hold|continue|resume|restart|use|take|add|increase|decrease|taper|switch|prescribe|refill|order|schedule|repeat|get|obtain|refer|send|"
                     r"return|follow[- ]?up|come back|back in|see (?:me|us|you|her|him|them)|re-?check|rtc|observe|monitor)\b", I)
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
            begin = a + (m.end("stop") if m["stop"] else m.end() if kind == "both" else 0)             # "Plan continue latanoprost": the word belongs to what was said
            out.append((kind, a + m.start(), begin, sent[:m.start()]))
            seen = kind == "assessment"
    return out


def read(text: str) -> dict[str, str]:
    """What was said behind each heading; a kind that is not sure is left out."""
    heads, out, begun, others, eyes = _headings(text), {"assessment_text": [], "plan_text": []}, None, False, 0
    if any(re.match(r"\W*assessment", text[at:], I) for _, at, _, _ in heads):
        heads = [h if not (re.match(r"\W*impression", text[h[1]:], I) and TEST.search(" ".join(text[:h[1]].split()[-6:]))) else ("other", h[1], h[1], "") for h in heads]
    for n, (kind, at, begin, before) in enumerate(heads):
        if kind == "other":
            if NEXT.match(text[at:]):
                break
            continue
        end = heads[n + 1][1] if n + 1 < len(heads) else len(text)
        body, ahead = text[begin:end], text[max(heads[n - 1][2] if n else 0, at - 150):at]
        if kind != "plan" or begun is None and not others:                         # a plan goes with the assessment before it
            near = len(ahead) - len("".join(re.findall(r"\S+\s*", ahead)[-6:]))
            others = any(m.end() > near for m in NOT_TODAY.finditer(ahead)) or bool(re.match(r"\W*impression", text[at:], I) and SCANNED.search(ahead[near:]))
        if kind == "plan" and begun is None and OWNED.search(text[at - len(ahead):at]):
            others = True                                      # "Dr. Patel's impression: tear. Plan: laser.": no heading of ours, so no plan of ours
        if others and kind == "plan" and begun is not None:
            return {}                                          # a report quoted between today's assessment and the plan: never drop the plan alone
        if others or kind == "plan" and begun is None and LISTED.search(before):
            continue
        eyes += bool(EYE.search(ahead))
        if not sr.words(body):
            if n + 1 < len(heads) and not re.search(r"[.:\n]", text[at:end]):
                return {}                                      # "assessment, plan, and risks": talk about them
            continue
        said = re.sub(rf"^\W*{_NAME}", "", body, flags=I)
        if NO_HEADING.match(said) and (kind != "plan" or begun is None) or kind != "plan" and SAME.match(said):
            continue
        begun = at if begun is None else begun
        parts: dict[str, list[str]] = {"assessment_text": [], "plan_text": []}
        into, orders = "plan_text" if kind == "plan" else "assessment_text", []
        for a, z in sr.sentences(body):
            s = body[a:z]
            if kind == "both" and ITEM.match(s):
                into = "assessment_text"
            if into == "assessment_text" and parts[into]:
                if ORDERED.match(s) and not STATED.match(s) and not (kind == "assessment" and heads[n + 1:n + 2] and heads[n + 1][0] == "plan"):
                    if kind == "both":
                        into = "plan_text"
                    else:
                        orders.append(s)                       # orders end an assessment, but not one that goes on: "1, glaucoma. Continue latanoprost. 2, wet AMD."
                        continue
            parts[into] += [*orders, s]
            orders = []
        for k, said in parts.items():
            if said:
                out[k].append(FILLER.sub("", " ".join(said)).strip(" \t\n,;:.-–—"))
    if begun is not None and EXAMINED.search(text[begun:]):
        return {}                                              # today's exam comes before today's assessment: this one was retold ("She went to urgent care Saturday, assessment, ...")
    if eyes and any(len(x) > 1 for x in out.values()):
        return {}                                              # "Right eye: Assessment: ... Left eye: Assessment: ...": which eye a line means would be lost
    if any(len(x) > 1 for x in out.values()) and AGAIN.search(text[begun:]):
        return {}
    return {k: "\n".join(x) for k, x in out.items() if any(x)}


def _return_only(follow_up: str, note: str, plan: str) -> str:
    """The return visit alone, when the note holds the other words of that sentence: the box held the whole plan. Else the words as they are."""
    m = FOLLOW.search(follow_up)
    if not m:
        return follow_up
    cut = max((x.end() for x in re.finditer(r"[,;.:]\s*|\b(?:and|then)\s+", follow_up[:m.start()])), default=0)
    head, rest = follow_up[:cut], follow_up[cut:]
    if re.search(r"\b(?:if|unless|when|tomorrow|come in|24|48)\b", head, I):
        return follow_up                                       # a condition, or another visit
    if heads := _headings(head, seen=True):
        head = head[heads[-1][2]:]
    held = " ".join(sr.words(note))
    if not cut or not returns.named_visits(rest, field=True) or " ".join(sr.words(rest)) not in " ".join(sr.words(plan)) \
            or any(" ".join(sr.words(c)) not in held for c in re.split(r"[,;.]\s", head)) or returns.return_days(rest, plan) != returns.return_days(follow_up, plan):
        return follow_up
    return rest


def fill(result, transcript: str) -> None:
    f = result.findings
    for k, said in read(cov.physician_words(transcript)).items():
        if not (getattr(f, k) or "").strip():
            setattr(f, k, said)
    if result.follow_up and f.plan_text:
        result.follow_up = _return_only(result.follow_up, f"{f.assessment_text or ''} {f.plan_text}", f.plan_text)
