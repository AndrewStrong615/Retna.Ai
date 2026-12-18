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
# "and" separates two events when what follows starts a new subject or a new time ("... last week and today we ...")
CLAUSE_SEP = re.compile(r";\s*|,\s*|\s+(?:but|while|whereas|although|though|however|except|then)\s+|"
                        r"\s+and\s+(?=(?:then\s+)?(?:we|i|you|he|she|they|if|unless|the|it|today|now|this|tomorrow|yesterday|did|do|performed|"
                        r"injected|gave|lasered|treated|removed|placed|applied|also|"
                        r"later|last|next|earlier|in\s+(?:19|20)\d\d|on\s+\w+day)\b)", I)
CONDITION_LEAD = re.compile(r"^\s*(?:and\s+|but\s+|so\s+|then\s+)?(?:if|unless|in case|should (?:the|it|that|there|she|he|you)|"
                            r"whether|depending on|once|when(?:ever)? (?:the|it|she|he|you))\b", I)
CONDITIONAL = re.compile(r"\b(if|unless|in case|whether|depending on|provided that|assuming|as long as|only when)\b", I)
SPECULATIVE = re.compile(r"\b(may|might|could|would|should|consider(?:ing|ed|s)?|contemplat(?:e|ed|ing)|weigh(?:ed|ing)|possibl[ey]|perhaps|maybe|option|options|potentially|"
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
TODAY = re.compile(r"\b(today|this morning|this afternoon|just now|right now)\b", I)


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


# A sentence ends at . ! ? ; followed by space or the end, but not at the period of an abbreviation ("Dr. Smith"). The
# same rule splits sentences in rules.py, so the extractor and the safety checks always see the same sentence.
NOT_ABBREV = r"(?<!\bDr)(?<!\bMr)(?<!\bMrs)(?<!\bMs)(?<!\bSt)(?<!\bProf)(?<!\bSr)(?<!\bJr)(?<!\bvs)(?<!\bapprox)"
SENT_END = re.compile(r"(?:" + NOT_ABBREV + r"\.|[!?;])(?=\s|$)")


def sentence_span(text: str, a: int, b: int) -> tuple[int, int]:
    """The sentence of `text` that holds [a, b)."""
    lo = 0
    for m in SENT_END.finditer(text, 0, a):
        lo = m.end()
    m = SENT_END.search(text, max(a, b - 1))
    return lo, (m.end() if m else len(text))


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
    if prev and (CONDITION_LEAD.search(prev) or REPORTED.search(prev)) and not any(r.search(prev) for _, r in L.PROC_RE):
        first -= 1
    return min(cl[first][0], a), max(cl[last][1], b)


def clause_context(text: str, a: int, b: int) -> str:
    x, y = clause_span(text, a, b)
    return text[x:y]


def conditional(ctx: str) -> bool:
    return bool(CONDITIONAL.search(ctx) or CONDITION_LEAD.search(ctx))


def not_done(ctx: str) -> bool:
    return bool(NOT_DONE.search(BENIGN_NEG.sub(" ", ctx)))


# --- the procedure EVENT model ----------------------------------------------------------------------------------
# A procedure mention is classified by four independent questions about its own clause, in this order of precedence:
#   1. did it happen at all?   negated / declined / canceled / deferred / almost / attempted -> not performed
#   2. is it real or imagined? conditional / speculative / discussed                          -> hypothetical
#   3. who did it, and when?   another provider or another encounter or a past time            -> historical
#                              a future time, scheduled, recommended                           -> planned
#   4. is completion stated?   a completion verb                                               -> completed
# and billing additionally needs 5. a CURRENT-ENCOUNTER anchor in the same clause ("today", "just now", "all done",
# "went well"), so "We injected Eylea OD in 2022" or an undated "we injected the right eye" are never billed.
# Time words are read per clause: "I injected OD last week and today we are checking the pressure" puts "today" in
# another clause, so it cannot make the injection current.

MONTHS = r"january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec"
DAYS = r"monday|tuesday|wednesday|thursday|friday|saturday|sunday"
PAST_TIME = re.compile(
    r"\b(yesterday|last (?:week|month|year|visit|time|appointment|night|spring|summer|fall|winter|" + DAYS + r")|"
    r"(?:a|an|one|two|three|four|five|six|seven|eight|nine|ten|several|few|couple of|\d+)\s+(?:days?|weeks?|months?|years?)\s+ago|ago|"
    r"in (?:19|20)\d\d|(?:19|20)\d\d|back in|on (?:" + DAYS + r")|in (?:" + MONTHS + r")\b|(?:" + MONTHS + r")\s+\d{1,2}(?:st|nd|rd|th)?|"
    r"\d{1,2}/\d{1,2}(?:/\d{2,4})?|earlier this (?:year|month|week)|previous(?:ly)?|prior|before|at (?:your|the|her|his) "
    r"(?:last|previous|prior|first|other) (?:visit|appointment)|last time|a while (?:back|ago)|years back|originally|already|"
    r"when (?:you|she|he) (?:were|was)|history of|status post|s/p)\b", I)
CURRENT_TIME = re.compile(r"\b(today|this morning|this afternoon|just now|right now|at this visit|during (?:this|today'?s) visit|"
                          r"here today|this visit)\b", I)
IN_VISIT = re.compile(r"\b(just (?:did|gave|injected|finished|placed|performed|completed|treated|removed|lasered)|"
                      r"went (?:well|fine|smoothly|great)|all done|is in now|we'?re (?:all )?done|that'?s done|finished (?:the|your))\b", I)
FUTURE_TIME = re.compile(r"\b(tomorrow|next (?:week|month|year|visit|time|appointment|" + DAYS + r")|later (?:today|this week)?|"
                         r"in (?:a|an|one|two|three|four|six|\d+) (?:days?|weeks?|months?)|soon|upcoming|"
                         r"at (?:your|the) next (?:visit|appointment))\b", I)
NOT_REALIZED = re.compile(r"\b(almost|nearly|about to|tried to|try to|attempt(?:ed|ing)?(?: to)?|meant to|wanted to|intended to|"
                          r"(?:was|were) going to|(?:was|were) supposed to|could have|should have|would have|started to|"
                          r"aborted|abandoned|stopped (?:the|before)|unable to (?:complete|finish))\b", I)
RECOMMENDED = re.compile(r"\b(recommend\w*|advis\w*|suggest\w*|you (?:should|need to|would benefit)|i'?d like to|needs? (?:an?|the)|"
                         r"would benefit)\b", I)
SCHEDULED = re.compile(r"\b(schedul\w*|book\w*|set (?:you|her|him|them) up|on the calendar|put (?:you|her|him) down for)\b", I)
OTHER_PROVIDER = re.compile(
    r"\b((?:dr\.?|doctor)\s+[a-z]+\s+(?:injected|did|gave|performed|treated|lasered|removed|placed)|"
    r"(?:another|other|outside|previous|prior|old|former|referring|covering) (?:doctor|physician|surgeon|clinic|office|hospital|"
    r"practice|specialist|provider|retina (?:doctor|specialist))|your (?:other|old|previous|regular|retina) (?:doctor|eye doctor|"
    r"specialist|surgeon)|(?:at|in) (?:the|an?) (?:er|emergency room|emergency department|hospital|urgent care)|elsewhere|"
    r"(?:they|he|she) (?:injected|did|gave|performed|treated|lasered|removed|placed))\b", I)


# Counterfactual ("I wish we had injected"): the words describe the opposite of what happened.
COUNTERFACTUAL = re.compile(r"\b(wish(?:ed|es)?|if only|had (?:we|i|they|he|she) (?:injected|done|treated|lasered|performed)|"
                            r"hop(?:e|ed|es|ing)|pretend\w*|imagin\w*|what if|as if|supposing|suppose|dream\w*)\b", I)
# Hearsay: someone's belief or claim about what was done ("the patient thinks I injected", "you said you had a shot").
# Repeating a belief does not confirm it, whoever repeats it. The reporting verb must be followed by the agent or the
# thing ("thinks I injected", "said the injection went well"); "reports no pain after the injection" is not hearsay.
STRONG_REPORT = (r"(?:thinks?|thought|believes?|believed|says?|said|claims?|claimed|insists?|insisted|remembers?|recalls?|recalled|"
                 r"heard|assum(?:es|ed|ing)|suspects?|guess(?:es|ed)?|told (?:me|us)|(?:was|were|been) told)")
WEAK_REPORT = r"(?:mentioned|reports?|reported)"
REPORTED = re.compile(r"\b" + STRONG_REPORT + r"\s+(?:that\s+)?(?!no\b|not\b|nothing\b|some\b|any\b|that\b|to\b|it (?:hurts|is sore))\w+|"
                      r"\b" + WEAK_REPORT + r"\s+(?:that\s+)?(?:you|i|we|he|she|they|it|someone|the (?:doctor|nurse|physician|surgeon|"
                      r"injection|laser|procedure|surgery|treatment|oct|scan|study|test)|her|his|their|your|my|dr\.?\s+\w+)\b|"
                      r"\b(?:according to|per (?:the )?(?:patient|family|mom|dad|wife|husband|chart|records?|notes?|report)|supposedly|"
                      r"allegedly|apparently|reportedly|rumou?r\w*)\b|\byou (?:said|mentioned|told me|think|thought|believe|recall|remember)\b", I)
# Another provider, by place or by name or role. Elsewhere / earlier -> an earlier event; a named colleague or staff member
# "today" could be this practice, so it is kept for the physician to confirm and is not billed.
ELSEWHERE = re.compile(
    r"\b((?:another|other|outside|previous|prior|old|former|referring|covering|different) (?:doctor|physician|surgeon|clinic|office|hospital|"
    r"practice|specialist|provider|facility|center|centre|eye doctor|retina (?:doctor|specialist))|your (?:other|old|previous|regular|"
    r"retina) (?:doctor|eye doctor|specialist|surgeon)|(?:at|in) (?:the|an?) (?:er|emergency room|emergency department|hospital|"
    r"urgent care)|elsewhere|(?:from|at|in) (?:the )?outside|outside (?:report|oct|scan|study|records?|imaging|films?|photos?)|"
    r"(?:report|records?|images?|films?|scans?|results?|study) (?:sent|came|received|faxed|from (?:the |an? )?(?:outside|referring|other|another))|"
    r"sent (?:over|by|from)|(?:dr\.?|doctor)\s+[a-z]+(?:'s)?\s+(?:office|clinic|practice|group|hospital)|"
    r"from\s+(?:dr\.?|doctor)\s+[a-z]+)\b", I)
STAFF = r"(?:the |our |my |a |an )?(?:nurse|technician|tech|assistant|resident|fellow|medical student|student|scribe|optometrist|colleague|partner|np|pa)"
PERFORMER_OTHER = re.compile(
    r"\b((?:dr\.?|doctor|prof\.?)\s+[a-z]+\s+(?:injected|did|gave|performed|treated|lasered|removed|placed|applied)|"
    r"by (?:dr\.?|doctor|prof\.?)\s+[a-z]+|" + STAFF + r"\s+(?:injected|did|gave|performed|treated|lasered|removed|placed|applied)|"
    r"by " + STAFF + r"|(?:they|he|she) (?:injected|did|gave|performed|treated|lasered|removed|placed))\b", I)


def procedure_event(ctx: str) -> dict | None:
    """Classify one procedure mention from its clause. Returns {status, temporality, certainty, note, this_visit} or None
    when the words do not say what happened (nothing is assumed)."""
    clean = BENIGN_NEG.sub(" ", ctx)
    if NOT_DONE.search(clean):
        word = NOT_DONE.search(clean).group(0).lower()
        status = ("deferred" if re.match(r"defer|postpon|reschedul|hold|held", word) else
                  "declined" if re.match(r"declin|refus", word) else "canceled" if word.startswith("cancel") else "not_performed")
        return dict(status=status, temporality="current", certainty="negated", note=status.replace("_", " "), this_visit=False)
    if NOT_REALIZED.search(clean):
        return dict(status="almost", temporality="current", certainty="negated",
                    note="not completed (" + NOT_REALIZED.search(clean).group(0).lower() + ")", this_visit=False)
    if COUNTERFACTUAL.search(clean):
        return dict(status="counterfactual", temporality="current", certainty="negated",
                    note="not done (" + COUNTERFACTUAL.search(clean).group(0).lower() + ")", this_visit=False)
    if conditional(ctx):
        return dict(status="conditional", temporality="hypothetical", certainty="asserted", note="conditional", this_visit=False)
    if SPECULATIVE.search(ctx):
        return dict(status="considered", temporality="hypothetical", certainty="asserted", note="discussed, not decided",
                    this_visit=False)
    if ELSEWHERE.search(ctx) or (PERFORMER_OTHER.search(ctx) and not CURRENT_TIME.search(ctx)):
        return dict(status="other_provider", temporality="historical", certainty="asserted",
                    note="performed by another provider or elsewhere", this_visit=False)
    if PAST_TIME.search(ctx) or (HISTORY.search(ctx) and not CURRENT_TIME.search(ctx)):
        return dict(status="earlier", temporality="historical", certainty="asserted", note="performed at an earlier time",
                    this_visit=False)
    if SCHEDULED.search(ctx):
        return dict(status="scheduled", temporality="planned", certainty="asserted", note="scheduled", this_visit=False)
    if RECOMMENDED.search(ctx):
        return dict(status="recommended", temporality="planned", certainty="asserted", note="recommended", this_visit=False)
    if FUTURE_TIME.search(ctx) or FUTURE.search(ctx):
        return dict(status="planned", temporality="planned", certainty="asserted", note=None, this_visit=False)
    if (L.COMPLETED.search(ctx) or IN_VISIT.search(ctx)) and REPORTED.search(ctx):
        return dict(status="reported", temporality="completed", certainty="uncertain",
                    note="reported by someone else, not confirmed by the physician; not billed", this_visit=False)
    if (L.COMPLETED.search(ctx) or IN_VISIT.search(ctx)) and PERFORMER_OTHER.search(ctx):
        return dict(status="performer_unclear", temporality="completed", certainty="uncertain",
                    note="performed by someone other than the physician (named); confirm who did it; not billed", this_visit=False)
    if L.COMPLETED.search(ctx) or IN_VISIT.search(ctx):
        this_visit = bool(CURRENT_TIME.search(ctx) or IN_VISIT.search(ctx))
        return dict(status="performed_this_visit" if this_visit else "performed_undated", temporality="completed",
                    certainty="asserted", note=None if this_visit else "completion stated without a time; not billed",
                    this_visit=this_visit)
    if L.PLANNED.search(ctx):
        return dict(status="planned", temporality="planned", certainty="asserted", note=None, this_visit=False)
    return None


def procedure_status(ctx: str) -> tuple[str, str, str | None] | None:
    """(temporality, certainty, note): the event model reduced to the Fact fields."""
    e = procedure_event(ctx)
    return None if e is None else (e["temporality"], e["certainty"], e["note"])


def completion_supported(ctx: str) -> bool:
    """Billing gate: the words must say the procedure was done, by us, at THIS encounter."""
    e = procedure_event(ctx)
    return e is not None and e["status"] == "performed_this_visit"


def completion_supported_at(text: str, a: int, b: int) -> bool:
    """Billing gate with its context: the procedure mention at text[a:b] must be performed at THIS encounter.
    A clause with no time of its own may take "today" from another clause of the same sentence only when that clause is
    also about a procedure and the sentence names no other time or provider ("We did not inject the right eye today, but
    the left eye was injected"). It never takes it from a clause about something else ("I injected OD last week and today
    we are just checking the pressure": the injection clause has its own past time)."""
    ctx = clause_context(text, a, b)
    e = procedure_event(ctx)
    if e is None or e["temporality"] != "completed":
        return False
    if e["this_visit"]:
        return True
    sa, sb = sentence_span(text, a, b)
    sentence = text[sa:sb]
    if PAST_TIME.search(sentence) or OTHER_PROVIDER.search(sentence) or ELSEWHERE.search(sentence) \
            or PERFORMER_OTHER.search(sentence) or REPORTED.search(sentence) or COUNTERFACTUAL.search(sentence) \
            or FUTURE_TIME.search(ctx) or CURRENT_TIME.search(ctx):
        return False
    for ca, cb in clauses(text, sa, sb):
        other = text[ca:cb]
        if other in ctx or not CURRENT_TIME.search(other):
            continue
        if any(r.search(other) for _, r in L.PROC_RE):
            return True
    return False


def past_time(ctx: str) -> bool:
    return bool(PAST_TIME.search(ctx) or OTHER_PROVIDER.search(ctx) or ELSEWHERE.search(ctx))


# --- the imaging EVENT model ----------------------------------------------------------------------------------------
# Same questions as for procedures, asked of a study's RESULT: is a result stated, is the study today's or an earlier or an
# outside one, is it someone's say-so. A comparison ("... less fluid than in 2022", "stable compared with last year") talks
# about the OLD study, so the time words inside the comparison do not make today's study old; the time words that describe
# the study itself ("The OCT from 2022 shows ...", "Last year the OCT showed ...") do.
CMP_TAIL = re.compile(r"\b(?:compared (?:to|with)|relative to|versus|vs\.?|than|(?:unchanged|stable|improved|worse|better|new|"
                      r"progress\w*|changed|different)\s+(?:from|since))\b[^,;]*", I)
PAST_VERB = {"showed", "demonstrated", "revealed", "looked", "was", "were", "had", "found"}


def imaging_event(ctx: str) -> dict | None:
    """Classify a study's result stated in `ctx`. Returns {status, temporality, certainty, note, billable} or None when
    there is no stated result of a study that was done (a question, an order, a condition, a study not done)."""
    m = L.IMAGING.search(ctx)
    if not m or ctx.rstrip().endswith("?"):
        return None
    if conditional(ctx) or SPECULATIVE.search(ctx) or FUTURE.search(ctx) or L.ORDER_CUE.search(ctx) or COUNTERFACTUAL.search(ctx):
        return None
    if STUDY_NOT_DONE.search(ctx[:m.start()]) or re.search(r"\b(not|wasn'?t|weren'?t|couldn'?t|could not|unable)\b[^.]{0,25}\b(done|obtained|"
                                                      r"performed|done today|available|get|take)\b", ctx, I):
        return None
    v = L.INTERPRET.search(ctx, m.end())
    if not v:
        return None
    # the words that describe the study (before the result verb) and the result words minus any comparison
    own = ctx[:v.start()] + " " + CMP_TAIL.sub(" ", ctx[v.start():])

    def ev(status, temporality, certainty, note, billable=False):
        return dict(status=status, temporality=temporality, certainty=certainty, note=note, billable=billable)
    if ELSEWHERE.search(own) or PERFORMER_OTHER.search(own):
        return ev("outside", "historical", "asserted", "result of an outside or another provider's study; not billed")
    if PAST_TIME.search(own):
        return ev("earlier", "historical", "asserted", "result of an earlier study; not billed")
    if REPORTED.search(ctx):
        return ev("reported", "current", "uncertain", "result reported by someone else, not read by the physician; not billed")
    if v.group(0).lower() in PAST_VERB and not CURRENT_TIME.search(ctx):
        return ev("earlier", "historical", "asserted", "past tense with no date, treated as an earlier result; not billed")
    return ev("today" if CURRENT_TIME.search(ctx) else "stated", "current", "asserted", None, billable=True)


def interpretation_supported(ctx: str) -> bool:
    """Billing gate: today's (or, in the present tense, the visit's) result is stated by the physician, unconditionally."""
    e = imaging_event(ctx)
    return bool(e and e["billable"])


def interpretation_supported_at(text: str, a: int, b: int) -> bool:
    return interpretation_supported(clause_context(text, a, b))
