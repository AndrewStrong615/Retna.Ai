"""Clinical event reconciliation: what was actually said about WHICH event, after repeats, corrections and withdrawals.

Facts come from an extractor (rules.py or the provider in claude.py); both paths end here, so they are reconciled by the
same code. Three jobs, each with one mechanism:

1. CORRECTIONS ("Sorry, I meant the left eye", "That was canceled", "Ignore what I said earlier") are found in the utterance
   TEXT (`detect`), independent of the extractor, and resolved to the clinical event they are about (`apply`):
     * the target is chosen by what the correction names (a kind of event) and by position: the latest statement before it;
     * an eye change moves ONLY the events of that statement; a procedure is never changed because an exam finding
       mentioned an eye, and the reverse;
     * if the target cannot be told (several kinds in one statement, a run of statements that all said the same eye, nothing
       recent, "ignore what I said earlier"), NOTHING is changed: the affected facts are held (status "contradicted"), a
       blocking clarification is raised, and no billing suggestion is made for them.
2. WITHDRAWALS of a named event ("we did not do an OCT today", a later negated procedure) end the earlier assertion of the
   same event (same kind, same eye or no eye named): superseded when the physician says so in correcting words, otherwise a
   blocking contradiction.
3. REPEATS: the same event mentioned again (same kind, procedure, eye, time, performer) is one event: the later mention
   is kept as evidence of the first, never as a second event or a second billing line. "Another", "a second", "again"
   or a different drug in the same eye makes the count unknown: the additional mention is held for clarification.

4. NEGATED EYES ("not the left eye") are never a target: they hold the event (the eye cannot be established). WRONG PATIENT
   quarantines what was said (nothing is ever moved to another chart). CONTRADICTIONS between two statements of one event
   (an OCT with and without fluid, two different instructions for one drug) hold both unless the second is a spoken correction.

Everything stays in the output for audit (status, notes, evidence); the original quotations are never edited. Text for the
draft's plan / assessment / orders is derived from the RESOLVED fact when the quotation no longer matches it (`display`).
"""
import functools
import hashlib
import re
from dataclasses import dataclass, field, replace

from . import lexicon as L
from . import safety as S

# categories a correction can change by eye, and those that matter for the note / billing
EYE_BOUND = {"exam_finding", "measurement", "procedure", "prescription", "order", "imaging_interpretation", "assessment"}
EVENT_CATS = EYE_BOUND | {"medication", "follow_up", "patient_instruction"}
EYE_WORDS = {"OD": "right eye", "OS": "left eye", "OU": "both eyes"}
NEAR_UTTERANCES = 4            # an unnamed target must be within this many utterances
DISTINCT = re.compile(r"\b(another|a second|the second|second|third|again|additional|an extra|one more|repeat(?:ed)?)\b", re.I)

# --- finding corrections in the words ------------------------------------------------------------------------------------
MARK = re.compile(r"\b(sorry|oops|wait|actually|correction|scratch that|strike that|i mean|i meant|make that|let me correct|"
                  r"my mistake|i misspoke|never ?mind|hold on)\b", re.I)
EYE_FIX = re.compile(r"\b(that was|it was|it'?s|i mean|i meant|make that|should (?:be|have been)|not the)\b", re.I)
OTHER_EYE = re.compile(r"\b(?:the )?(?:other|opposite|wrong|fellow) (?:eye|one|side)\b", re.I)
_REF = r"(?:(?:that|this|these|those)(?:\s+\w+){0,2}?|it|them)"      # "that", "that injection", "that Eylea injection"
_REFE = r"(?:" + _REF[3:-1] + r"|the\s+(?:right|left)(?:\s+eye)?(?:\s+\w+){0,2}?)"        # also "the right eye injection"
PATIENT_OK = re.compile(r"\b(?:it|this|that|he|she|they)(?:'s| is| was| are)? (?:actually |in fact |indeed )?(?:the |our )?(?:right|correct) patient\b|"
                        r"\b(?:right|correct) patient after all\b|\bnot the wrong patient\b", re.I)
WRONG_PATIENT = re.compile(r"\bwrong (?:patient|chart|person|record|file)\b|\b(?:for|about|on) (?:a |an |the )?(?:different|another|other|wrong) "
                           r"(?:patient|person|chart)\b|\b(?:another|different|other|wrong) patient'?s\b|\bnot (?:this|my|the) (?:patient|chart)\b|\bmix(?:ed|ing)? up (?:the |two )?(?:patients?|charts?)\b", re.I)
# Who the patient is: spoken words NEVER release a wrong-patient hold (round 10). A hold is released only by the explicit,
# authenticated physician action `AmbientSession.resolve_identity`. The patterns below only decide (a) whether a sentence is
# about identity at all, so it opens a hold, and (b) whether it reads as a plain affirmation, which is attached to the open
# hold as EVIDENCE for the physician to see. Neither pattern decides that anything is safe.
_FILLER = r"(?:(?:yes|yeah|yep|okay|ok|right|correct|confirmed|no,? wait|wait|actually|sorry|well|so|um|uh)[,.\s]+)*"
_AFFIRM_CORE = (r"(?:(?:it|this|that|he|she|they)(?:'s| is| was| are)?\s+(?:in fact |indeed |definitely |actually |absolutely )?"
                r"(?:the |our )?(?:right|correct) patient(?: after all)?|(?:it|this|that)(?:'s| is| was)? not the wrong patient|"
                r"(?:the )?(?:patient )?identity (?:is )?confirmed)")
AFFIRMATION = re.compile(r"\W*" + _FILLER + _AFFIRM_CORE + r"[.!]?\s*$", re.I)       # evidence for the physician; releases NOTHING
_RIGHT_PT = re.compile(r"\b(?:right|correct|same|wrong)\s+(?:patient|person|chart|record|file)\b|\b(?:patient|chart)\s+(?:identity|is wrong)\b", re.I)
_TOPIC = re.compile(r"\bidentity\b|\bverif\w*\s+(?:the |this |that |their |which )?(?:patient|chart|name|dob)|"
                    r"\b(?:can'?t|cannot|unable to|haven'?t|not|never)\s+(?:\w+\s+)?(?:verify|confirm|identify)\b[^.?!]*\b(?:patient|chart|person)\b|"
                    r"\bwhich patient\b|\bwhose chart\b|\bmix\w* up\b|\bsame patient\b", re.I)


def identity(text: str) -> str | None:
    """"ok" (a plain affirmation: evidence only), "wrong" (says or implies another patient / chart) or "doubt" (any other sentence about
    who the patient is), or None when the sentence is not about identity."""
    low = text.strip()
    if AFFIRMATION.match(low):
        return "ok"
    if WRONG_PATIENT.search(low) or re.search(r"\b(?:not|isn'?t|wasn'?t|aren'?t|never|no longer)\s+(?:\w+\s+){0,2}?(?:right|correct)\s+(?:patient|person|chart|record|file)\b", low, re.I):
        return "wrong"
    return "doubt" if (_RIGHT_PT.search(low) or _TOPIC.search(low)) else None


WITHDRAW = re.compile(
    r"\b(?:ignore|disregard|scratch|strike|forget|never ?mind)\b(?: (?:that|it|this|what i (?:just )?said|my last(?: statement)?|the last one))?|"
    r"\b(?:we|i)\s+(?:did not|didn'?t|never|haven'?t|have not)\s+(?:actually\s+)?(?:do|did|perform|give|inject|order|start|get|take|have)\s+" + _REF + r"\b|"
    r"\b" + _REF + r"\s+(?:was|is|got|has been|had been)\s+(?:canceled|cancelled|called off|aborted|wrong|incorrect|a mistake|not (?:right|true|done|correct))|"
    r"\b(?:we )?decided against\s+" + _REF + r"\b|\bwe(?:'re| are) not (?:doing|going to do)\s+" + _REF + r"\b", re.I)
# Numbers that say WHERE or WHEN, not how much: a room, a bed, a clock time, an age, a calendar date. They never hide a correction
# (measurements and doses, the numbers left after removing these, still do).
_MONTH = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|(?-i:May)|june?|july?|aug(?:ust)?|sept?(?:ember)?|(?-i:Oct(?:ober)?)|"
          r"nov(?:ember)?|dec(?:ember)?)")
_DATE = (r"\b" + _MONTH + r"\.?\s+\d{1,2}(?:st|nd|rd|th)?(?:,?\s*(?:19|20)\d\d)?\b|\b\d{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?" + _MONTH +
         r"\b(?:,?\s*(?:19|20)\d\d)?|\b(?:on|from|dated|since)\s+(?:0?[1-9]|1[0-2])/(?:0?[1-9]|[12]\d|3[01])(?:/\d{2,4})?\b")
CONTEXT_NUM = re.compile(r"\b(?:room|rm|bed|chair|bay|lane|station|suite|floor|table|pod|cubicle|OR|unit|exam)\s*(?:lane\s*)?#?\s*\d+[A-Za-z]?\b|#\d+\b|"
                         r"\b\d{1,2}(?::\d\d)?\s*(?:am|pm|a\.m\.|p\.m\.)(?!\w)|\b\d{1,2}\s*o'?clock\b|\b\d{1,2}:\d\d\b|"
                         r"\b\d{1,3}[- ](?:years?|yrs?)[- ]old\b|\b\d{1,3}\s*(?:yo|y/o)\b|\b(?:patient|he|she|they)(?: is|'s|'re| are)\s+\d{2,3}\b|"
                         + _DATE, re.I)
DATED_FIX = re.compile(r"\b" + _REFE + r"\s+(?:was|is)\s+(?:on|from|back on|dated)?\s*(?:the\s+)?(?:" + _DATE.replace(r"\b", "", 1) + r")", re.I)


def _context_free(sent: str) -> str:
    return CONTEXT_NUM.sub(" ", sent)


UNCLEAR_SCOPE = re.compile(r"\b(?:earlier|before that|previously|a while ago|from before|at the start|in the beginning)\b", re.I)
HISTORY_FIX = re.compile(r"\b" + _REFE + r"\s+(?:was|is)\s+(?:from\s+|in\s+|back in\s+)?(?:last (?:visit|time|year|month|week)|the last visit|"
                         r"before|previously|(?:\w+\s+)?(?:days?|weeks?|months?|years?) ago|(?:19|20)\d\d)\b", re.I)
OTHER_FIX = re.compile(r"\b" + _REFE + r"\s+(?:was|is)\s+(?:from\s+)?(?:another|the other|an? outside|the outside|the referring)\s+"
                       r"(?:doctor|clinic|provider|practice|office|specialist|hospital)|\banother (?:doctor|clinic|provider)'?s? "
                       r"(?:report|note|result|study|scan)\b", re.I)
HYPO_FIX = re.compile(r"\b" + _REFE + r"\s+(?:was|is)\s+(?:only|just|merely)\s+(?:a |an )?(?:possibility|idea|thought|option|hypothetical|maybe)|"
                      r"\bonly (?:a )?possibility\b|\b(?:we|i) (?:only|just) discussed\b", re.I)
# a NAMED event denied ("we did not do an OCT today", "cancel the OCT order"): only matters if that event was said before
NAMED_DENIAL = re.compile(r"\b(?:did not|didn'?t|never|haven'?t|have not|won'?t|will not|decided against|cancel(?:l?ed)?|call(?:ed)? off|"
                          r"no longer|not going to|skip(?:ped)?|drop(?:ped)?|scrap(?:ped)?|changed my mind about|no)\b", re.I)
DID = re.compile(r"\b(?:do|did|done|perform\w*|give|given|inject\w*|order\w*|start\w*|get|take|taken|obtain\w*|run|have|had|treat\w*|laser\w*)\b", re.I)
STUDY = {"optical coherence": "oct"}


@dataclass
class Correction:
    kind: str                    # eye | not_eye | flip | wrong_patient | withdraw | to_history | to_other_provider | to_hypothetical | unclear
    a: int                       # span of the correcting sentence inside the utterance
    b: int
    eye: str | None = None
    hint: tuple[tuple[str, ...], str | None] | None = None      # (categories, field) the sentence names
    explicit: bool = False       # a named event denied (not a pronoun like "that")
    cue: bool = False            # correcting words ("wait", "actually", "sorry"...)


def _norm(x):
    x = (x or "").lower()
    return STUDY.get(x, x[:-1] if x.endswith("s") and x[:-1] in ("scan", "photo") else x)


def _hint(sent: str):
    """What kind of event does the sentence name? (categories, field) or None. Vocabulary from lexicon.py, not a new list."""
    m = L.IMAGING.search(sent)
    if m:
        w = m.group(1).lower()
        return ("imaging_interpretation", "order"), _norm(w)
    for name, r in L.PROC_RE:
        if r.search(sent):
            return ("procedure", "order"), name
    for name, r in L.MED_RE:
        if r.search(sent):
            return ("prescription", "medication"), name
    return None


def _sentences(text: str):
    from .rules import sentences            # one sentence splitter for the whole package
    return list(sentences(text))


def detect(text: str, covered: list[tuple[int, int]] = ()) -> list[Correction]:
    """Corrections / withdrawals in `text` (see _detect). Pure in (text, covered), so the answer is remembered: every re-draft reads
    every utterance again, and long visits should not re-run the sentence rules on words that have not changed. Callers get their own
    copies (apply() reads them, nothing may share state through the memo)."""
    return [replace(c) for c in _detect(text, tuple(map(tuple, covered)))]


@functools.lru_cache(maxsize=8192)
def _detect(text: str, covered: tuple) -> tuple:
    return tuple(_detect_uncached(text, covered))


def _detect_uncached(text: str, covered) -> list[Correction]:
    """Corrections / withdrawals in `text`. `covered` = spans of sentences the extractor already turned into facts of their
    own (a restatement or a negated procedure). Those are reconciled as facts, not as corrections, EXCEPT sentences that point
    back at an earlier event ("that injection was last week", "that was canceled", "wrong patient"): the extractor may have
    made a fact of those words too, and the pointing is what matters (`apply` then drops that fact)."""
    out: list[Correction] = []
    for a, b in _sentences(text):
        cov = any(x < b and y > a for x, y in covered)
        sent = text[a:b]
        low = sent.strip()
        words = len(low.split())
        cue = bool(MARK.search(low))
        hint = _hint(sent)
        pos, neg = L.split_eyes(sent)
        eye = next(iter(pos)) if len(pos) == 1 else None
        who = identity(low)                                     # who the patient is outranks every number in the sentence
        if who == "ok":
            out.append(Correction("patient_ok", a, b, cue=cue))
            continue
        if who:
            out.append(Correction("wrong_patient", a, b, cue=cue))
            continue
        if re.search(r"\d", _context_free(sent)) and not re.search(r"(?:19|20)\d\d|\d+\s+(?:days?|weeks?|months?|years?)", sent):
            continue                                            # a measurement or dose, not a correction
        if UNCLEAR_SCOPE.search(low) and WITHDRAW.search(low):
            out.append(Correction("unclear", a, b, cue=cue))
        elif HISTORY_FIX.search(low):
            out.append(Correction("to_history", a, b, eye=eye, hint=hint, cue=cue))
        elif DATED_FIX.search(low):
            out.append(Correction("dated", a, b, eye=eye, hint=hint, cue=cue))
        elif OTHER_FIX.search(low):
            out.append(Correction("to_other_provider", a, b, eye=eye, hint=hint, cue=cue))
        elif HYPO_FIX.search(low):
            out.append(Correction("to_hypothetical", a, b, eye=eye, hint=hint, cue=cue))
        elif WITHDRAW.search(low) and not hint:
            out.append(Correction("withdraw", a, b, cue=cue))
        elif cov:
            continue
        elif OTHER_EYE.search(low) and words <= 12 and (cue or EYE_FIX.search(low)):
            out.append(Correction("flip", a, b, hint=hint, cue=cue))
        elif hint and (WITHDRAW.search(low) or (NAMED_DENIAL.search(low) and DID.search(low))) and not S.conditional(low) \
                and not S.SPECULATIVE.search(low):
            # a NAMED event denied or dropped ("we did not do an OCT", "scratch that, no injection OD", "that injection was canceled")
            out.append(Correction("withdraw", a, b, eye=eye if eye in ("OD", "OS") else None, hint=hint, explicit=True,
                                  cue=cue or bool(WITHDRAW.search(low))))
        elif (pos or neg) and words <= 12 and not rules_structure(sent) and not any(r.search(sent) for _, r in L.SYMPTOM_RE):
            if eye and (cue or EYE_FIX.search(low) or neg):
                out.append(Correction("eye", a, b, eye=eye, hint=hint, cue=cue))
            elif neg and not pos:
                out.append(Correction("not_eye", a, b, eye=next(iter(neg)), cue=cue))
    return out


def rules_structure(sent: str):
    from .rules import structure_at
    return structure_at(sent)


# --- applying them to the builder's facts -------------------------------------------------------------------------------
# `B` is reconcile.Builder: B.facts, B.pos (fact id -> (utterance index, sentence start)), B.fact_utt, B.fact_speaker,
# B.changed (fact ids whose structured state no longer matches their quotation), B.issue(...).

def _sentence_key(u, a: int, b: int) -> tuple[int, int]:
    return u.index, S.sentence_span(u.text, a, b)[0]


def _patient_held(B) -> set:
    """Statements held because the patient is in doubt. A later correction still applies to them (it is kept for when, and if,
    they are released), and releasing the patient doubt never releases what another open question still holds."""
    return {f.id for h in B.holds if h.open and h.kind == "patient" for f in h.facts if f.status == "contradicted"}


def _cands(B, u, key, corr: Correction):
    """Active physician statements before the correction, restricted by what the correction names (a kind of event, an eye)."""
    out = []
    pheld = _patient_held(B)
    for f in B.facts:
        if (f.status != "active" and f.id not in pheld) or f.source != "physician_statement":
            continue
        if B.pos.get(f.id, (-1, -1)) >= key:
            continue
        if corr.hint:
            cats, field = corr.hint
            if f.category not in cats or (field and field != _norm(f.field) and not re.search(r"\b" + re.escape(field), f"{f.value or ''} {f.text}".lower())
                                          and field != (f.medication.name if f.medication else None)):
                continue
        if corr.eye and corr.kind in ("to_history", "to_other_provider", "to_hypothetical", "withdraw") and f.eye not in (None, corr.eye):
            continue
        out.append(f)
    return out


def _group(B, cands, u, key, corr: Correction):
    """(facts, why_ambiguous). Without a named kind: the latest statement; refuse if it is far away, mixes kinds, or is one of
    several consecutive statements that said the same thing (how many does the correction cover?)."""
    if not cands:
        return [], "no earlier statement to correct"
    if corr.hint and corr.explicit:
        eyes = {f.eye for f in cands}
        if corr.eye is None and len(eyes - {None}) > 1 and len({B.pos[f.id] for f in cands}) > 1:
            return cands, "the eye is not named and the event was said for both eyes"
        return cands, None
    last = max(B.pos[f.id] for f in cands)
    grp = [f for f in cands if B.pos[f.id] == last]
    if u.index - last[0] > NEAR_UTTERANCES:
        return grp, "the statement it refers to is far back"
    if len({f.category for f in grp}) > 1 and not corr.hint:
        return grp, "the previous statement held different kinds of events (" + ", ".join(sorted({f.category for f in grp})) + ")"
    keys = sorted({B.pos[f.id] for f in cands}, reverse=True)
    if len(keys) > 1 and corr.kind in ("eye", "flip"):
        prev = [f for f in cands if B.pos[f.id] == keys[1]]
        if {f.category for f in prev} == {f.category for f in grp} and {f.eye for f in prev} == {f.eye for f in grp} \
                and keys[0][0] - keys[1][0] <= 1:
            return grp + prev, "several consecutive statements said the same eye; it is not clear how many the correction covers"
    return grp, None


def warning_id(encounter_id: str, segment_id: str, quote: str) -> str:
    """The id of a patient-identity hold: the visit, the segment that carried the warning and its words. It depends on nothing a
    later draft can change (offsets, neighbours), so ingest, every re-draft, a restore and a regeneration all derive the same id."""
    words = " ".join(quote.lower().split())
    return "idh_" + hashlib.sha256(f"{encounter_id}|{segment_id}|{words}".encode()).hexdigest()[:16]


def warnings(encounter_id: str, segment_id: str, text: str) -> list[tuple[str, str]]:
    """(hold id, words) of every identity warning in one segment's text, by the same detector the draft uses. Called when the
    segment arrives, so a warning that is revised or removed before any draft is still remembered."""
    t = text.strip()
    out = []
    for c in detect(t):
        if c.kind == "wrong_patient":
            q = t[c.a:c.b].strip()
            out.append((warning_id(encounter_id, segment_id, q), q))
    return out


def _quote(u, a, b) -> str:
    return u.text[a:b].strip()


def _derive(B, old, u, key, corr: Correction, **changes):
    """A resolved copy of `old`; the original stays, marked superseded (audit). Returns the new fact."""
    new = old.model_copy(deep=True)
    new.id = f"{old.id}~{len(B.facts)}"
    for k, v in changes.items():
        setattr(new, k, v)
    new.evidence = old.evidence + B.ev(u, corr.a, corr.b)
    what = "eye corrected" if corr.kind in ("eye", "flip") else corr.kind.replace("_", " ")
    new.notes = old.notes + [f"{what} by \"{_quote(u, corr.a, corr.b)}\""]
    held = next((h for h in B.holds if h.open and h.kind == "patient" and old in h.facts), None)
    old.status, old.superseded_by = "superseded", new.id
    if held is not None:                       # the patient is in doubt: the corrected copy stays held with the rest
        new.status = "contradicted"
        held.facts.append(new)
    B.facts.append(new)
    B.fact_speaker[new.id] = B.fact_speaker.get(old.id)
    B.fact_utt[new.id] = B.fact_utt.get(old.id)          # the ORIGINAL words (billing re-reads them)
    B.pos[new.id] = key
    B.order[new.id] = len(B.facts) - 1
    B.changed.add(new.id)
    return new


def _at_risk(B, u, facts, window=2 * NEAR_UTTERANCES, cats=("procedure", "imaging_interpretation")):
    """Facts a correction that could not be resolved may have been about: the ones it could reach and any billable event
    (procedure, study) of the last few statements. Exam findings stay: blanking them would lose true findings."""
    pheld = _patient_held(B)
    near = [f for f in B.facts if (f.status == "active" or f.id in pheld) and f.source == "physician_statement" and f.category in cats
            and (window is None or u.index - B.pos[f.id][0] <= window)]
    return list({f.id: f for f in list(facts) + near}.values())


def _hold(B, facts, kind, message, u, corr: Correction, hold_kind="scope"):
    """Unresolved: keep every candidate untouched in the output, mark it contradicted (out of the note, billing and plan) and
    ask the physician. The correction's words and the original quotations are both attached."""
    for f in facts:
        if f.status in ("active", "contradicted"):
            f.status = "contradicted"
            f.notes.append("held: " + message)
            f.evidence = f.evidence + B.ev(u, corr.a, corr.b)       # the correction stays with what it put in doubt
    what = ("Nothing was changed or billed for: " + "; ".join(f"\"{f.text.strip(' .')}\"" for f in facts[:4]) + ".") if facts \
        else "There is nothing earlier to hold, but the whole note needs a check."
    issue = B.issue(kind, True, f"{message} (said: \"{_quote(u, corr.a, corr.b)}\"). {what} Say what was meant.",
                    field=B.field_of(facts[0]) if facts else "ambient.correction", facts=facts,
                    evidence=B.ev(u, corr.a, corr.b) + [e for f in facts for e in f.evidence])
    quote = _quote(u, corr.a, corr.b)
    hid = warning_id(B.encounter_id, u.pieces[0].segment.id, quote) if hold_kind == "patient" else ""
    B.holds.append(Hold(hold_kind, (_sentence_key(u, corr.a, corr.b), 10 ** 9), list(facts), issue, id=hid, quote=quote))


def _absorb(B, u, key):
    """The extractor may have made a fact of the correcting sentence itself ("that injection was last week" -> a historical
    injection). It is the correction, not a new event: drop it once the correction found its target."""
    for f in B.facts:
        if f.status == "active" and B.pos.get(f.id) == key and B.fact_utt.get(f.id) is u and "~" not in f.id:
            f.status = "superseded"
            f.notes.append("this sentence only corrects an earlier statement")


def apply(B, u, speaker: str, corrections: list[Correction]):
    for corr in corrections:
        key = _sentence_key(u, corr.a, corr.b)
        cands = _cands(B, u, key, corr)
        kind = "laterality" if corr.kind in ("eye", "flip", "not_eye") else "uncertain"
        if corr.kind == "wrong_patient":
            # whoever says it: what was said may belong to another chart. Quarantine every billable event and prescription of
            # the visit (the scope is unknown), keep the evidence, move nothing anywhere, and ask.
            grp, _ = _group(B, cands, u, key, corr)
            _hold(B, _at_risk(B, u, grp, None, ("procedure", "imaging_interpretation", "prescription", "order")), "uncertain",
                  f"The {speaker} said or asked something that puts the patient's identity in doubt. Nothing was moved to another chart; the earlier statements "
                  "are held and the whole note needs a check", u, corr, hold_kind="patient")
            continue
        if corr.kind == "patient_ok":
            # a plain "it is the right patient": shown to the physician next to the open hold, as evidence. It releases nothing:
            # only AmbientSession.resolve_identity (an authenticated physician action) does.
            for h in [h for h in B.holds if h.kind == "patient" and h.open]:
                h.spoken.append(f"{speaker}: \"{_quote(u, corr.a, corr.b)}\"")
                h.issue.evidence = h.issue.evidence + B.ev(u, corr.a, corr.b)
            continue
        if corr.kind == "dated" and speaker == "physician":
            # "that injection was on December 3": this service does not know the visit date, so it cannot tell whether that is
            # today. The event is held (no billing, not in the note) and the physician is asked; nothing is guessed.
            grp, _ = _group(B, cands, u, key, corr)
            if grp:
                _hold(B, _at_risk(B, u, grp), "uncertain", "A date was given for an earlier event, and the visit date is not known "
                      "here, so it cannot be told whether it happened today", u, corr)
                _absorb(B, u, key)
            continue
        if corr.kind == "not_eye":
            # "not the left eye" excludes an eye; it never says which one WAS meant
            grp, why = _group(B, cands, u, key, corr)
            if grp:
                _hold(B, _at_risk(B, u, grp), "laterality", f"The correction names the {EYE_WORDS[corr.eye]} only to say it is NOT meant, "
                      "so the intended eye cannot be established", u, corr)
            continue
        if speaker != "physician":
            # someone else disagrees with what the physician said: a conflict for the physician to settle, never applied
            grp, _ = _group(B, cands, u, key, corr)
            if grp:
                B.issue("contradiction", True, f"The {speaker} said \"{_quote(u, corr.a, corr.b)}\" which would change what the "
                        "physician said. Not applied; confirm. Nothing is billed for it meanwhile.",
                        field=B.field_of(grp[0]), facts=grp, evidence=B.ev(u, corr.a, corr.b) + [e for f in grp for e in f.evidence])
            continue
        if corr.kind == "unclear":
            if cands:
                _hold(B, cands, "uncertain", "A correction does not say what it refers to", u, corr)
            continue
        grp, why = _group(B, cands, u, key, corr)
        if not grp and not why:
            continue
        if why:
            if corr.explicit and not grp:
                continue                          # a denial of something never said: nothing to undo
            if grp:
                _hold(B, _at_risk(B, u, grp), kind, f"A correction could not be matched to one statement: {why}", u, corr)
            continue
        if corr.kind in ("eye", "flip"):
            todo = [f for f in grp if f.category in EYE_BOUND]
            if not todo:
                _hold(B, _at_risk(B, u, grp), kind, "A change of eye does not fit the previous statement (not an eye-specific event)", u, corr)
                continue
            if corr.kind == "flip" and any(f.eye not in ("OD", "OS") for f in todo):
                _hold(B, _at_risk(B, u, todo), kind, "\"The other eye\" is ambiguous: the earlier statement did not name one eye", u, corr)
                continue
            for f in todo:
                eye = corr.eye if corr.kind == "eye" else ("OS" if f.eye == "OD" else "OD")
                if f.eye == eye:
                    continue
                _derive(B, f, u, key, corr, eye=eye, field=_rebind(f.field, eye))
        elif corr.kind == "withdraw" and corr.explicit and not corr.cue:
            _hold(B, grp, "contradiction", "An event was said and later said not to have happened, without a correction", u, corr)
        elif corr.kind == "withdraw":
            for f in grp:
                f.status = "superseded"
                f.notes.append(f"withdrawn: \"{_quote(u, corr.a, corr.b)}\"")
                f.evidence = f.evidence + B.ev(u, corr.a, corr.b)
                B.changed.add(f.id)
            _absorb(B, u, key)
        else:                                      # to_history / to_other_provider / to_hypothetical
            for f in grp:
                if f.category not in ("procedure", "imaging_interpretation", "order", "prescription") or (
                        corr.kind != "to_hypothetical" and f.category not in ("procedure", "imaging_interpretation")):
                    _hold(B, [f], kind, f"This correction ({corr.kind.replace('_', ' ')}) does not fit a {f.category}", u, corr)
                    continue
                temporality = "hypothetical" if corr.kind == "to_hypothetical" else "historical"
                cat = "ocular_history" if f.category == "procedure" and temporality == "historical" else f.category
                new = _derive(B, f, u, key, corr, temporality=temporality, category=cat)
                if corr.kind == "to_other_provider":
                    new.notes.append("performed by another provider or elsewhere")
            _absorb(B, u, key)


def _rebind(field, eye):
    if field and field[-3:] in ("_od", "_os", "_ou"):
        return field[:-3] + "_" + eye.lower()
    return field


# --- withdrawal by a later negated statement of the same event ----------------------------------------------------------

CORRECTING = re.compile(r"\b(wait|scratch that|never ?mind|correction|actually|my mistake|oops|disregard|i misspoke|let me correct|sorry|"
                        r"i mean|make that|forget that|ignore that)\b", re.I)
RX = ("prescription", "medication")


def _eye_hit(a, b) -> bool:
    """Could two statements be about the same eye? (an eye not named, or both eyes, could be either)"""
    return a is None or b is None or a == b or "OU" in (a, b)


def _cued(B, f) -> bool:
    """Did the physician say correcting words ("wait", "actually", "sorry") in the sentence of this statement?"""
    u = B.fact_utt.get(f.id)
    i = u.text.find(f.text) if u is not None else -1
    if i < 0:
        return False
    sa, _ = S.sentence_span(u.text, i, i + len(f.text))
    return bool(CORRECTING.search(u.text[sa:i + len(f.text)]))


def reversals(B):
    """A negated physician statement of an event (procedure, order, prescription) AFTER an asserted one of the same kind ends
    it, for the eye the denial covers only: "we did not inject the right eye" leaves a left-eye injection alone. With
    correcting words the denial replaces the event; without, the two disagree: ask. A denial that names no eye while the
    event was said for two eyes (or a denial of one eye while both eyes were said) cannot be applied to one of them: hold."""
    neg = [f for f in B.facts if f.category in ("procedure", "order", "prescription") and f.status == "active" and f.certainty == "negated"
           and f.temporality == "current" and f.source == "physician_statement" and not S.past_time(f.text)]
    for n in neg:
        targets = [e for e in B.facts if e.category == n.category and e.status == "active" and e.certainty == "asserted"
                   and e.temporality in ("completed", "planned") and e.source == "physician_statement"
                   and B.pos[n.id] > B.pos[e.id] and _ident(e) == _ident(n) and _eye_hit(n.eye, e.eye)]
        if not targets:
            continue
        unsure = (n.eye is None and len({e.eye for e in targets}) > 1) or (n.eye in ("OD", "OS") and any(e.eye == "OU" for e in targets))
        if unsure:
            for e in targets:
                e.status = "contradicted"
            B.issue("contradiction", True, f"\"{n.text.strip(' .')}\" does not say which eye it covers, but the {n.field or n.category} was "
                    "said for " + " and ".join(sorted({e.eye or "an unnamed eye" for e in targets})) + ". Confirm what was done in each eye; "
                    "nothing in these eyes is billed meanwhile.", field=B.field_of(targets[0]), facts=targets + [n])
            continue
        for e in targets:
            if _cued(B, n):
                e.status, e.superseded_by = "superseded", n.id
                n.notes.append(f"replaces the earlier \"{e.text}\" (spoken correction)")
            else:
                e.status = "contradicted"
                B.issue("contradiction", True, f"{e.field} was said (\"{e.text}\") and later said not to be (\"{n.text}\"). Confirm "
                        "which is true; nothing is billed meanwhile.", field=B.field_of(e), facts=[e, n])


def _ident(f) -> str:
    """What the event IS, apart from where and when: a procedure / study / order name or a drug."""
    if f.medication:
        return f.medication.name
    return (f.field or "").lower()


# --- one record of every open dispute ------------------------------------------------------------------------------------

@dataclass
class Hold:
    """An unresolved dispute about an event: the statements in doubt (all kept, none used), the blocking issue that tells the
    physician, and where it began. A later statement about the SAME event joins the hold instead of resolving it: repetition
    is not an answer. Only an explicit resolution closes it (a spoken correction restating the event; for a wrong-patient
    hold, a plain "it is the right patient")."""
    kind: str                    # conflict | patient | eye | scope
    pos: tuple                   # rank of the statement that opened it: later statements (by rank) can join
    facts: list
    issue: object
    open: bool = True
    id: str = ""                 # patient holds: stable across re-drafts, restores and extractors (built from the warning's words)
    quote: str = ""
    spoken: list = field(default_factory=list)       # later spoken statements about identity: evidence, never a release
    resolution: dict | None = None
    wrong_confirmed: bool = False
    orphan: bool = False         # its warning is no longer in the transcript (revised / removed): kept from the registry


def _grp(f) -> str:
    return "rx" if f.category in RX else f.category


def _same_slot(h: Hold, f) -> bool:
    return any(_grp(p) == _grp(f) and _ident(p) == _ident(f) and _eye_hit(p.eye, f.eye) for p in h.facts)


def _touches(h: Hold, f) -> bool:
    """Does statement `f` bear on this dispute? Always for a dispute about the patient / the eye; for a conflict only when `f`
    repeats or contradicts one of the held statements (another finding of the same study is independent)."""
    if h.kind != "conflict":
        return _same_slot(h, f)
    return any(_grp(p) == _grp(f) and _ident(p) == _ident(f) and _eye_hit(p.eye, f.eye) and _relation(p, f) != "distinct"
               for p in h.facts)


def disputed(B, f):
    """An open dispute that makes a statement of this event unusable (the report of a study in doubt withholds the study's code)."""
    return next((h for h in B.holds if h.open and _same_slot(h, f)), None)


# --- comparing statements of one event ---------------------------------------------------------------------------------------

_SIGS = [("qhs", r"nightly|at bedtime|every (?:night|evening)|each night|at night|qhs|before bed"),
         ("qam", r"every morning|each morning|in the morning|qam"),
         ("bid", r"twice (?:a |per )?(?:day|daily)|two times (?:a |per )?(?:day|daily)|\bbid\b|every (?:12|twelve) hours"),
         ("tid", r"three times (?:a |per )?(?:day|daily)|\btid\b"), ("qid", r"four times (?:a |per )?(?:day|daily)|\bqid\b"),
         ("qd", r"once (?:a |per )?(?:day|daily)|every day|\bdaily\b|\bqd\b|one time (?:a )?day"),
         ("qod", r"every other day"), ("weekly", r"\bweekly\b|once a week"), ("prn", r"as needed|\bprn\b")]
_ATTRS = {
    "strength": r"\d+(?:\.\d+)?\s*(?:%|mg|mcg|g|ml|iu|units?)(?![a-z])",
    "dose": r"(?:\d+|one|two|three|a)\s+(?:drops?|tablets?|pills?|capsules?|puffs?|applications?)",
    "route": r"\b(?:ointment|gel|oral(?:ly)?|by mouth|topical(?:ly)?|intravitreal|subconjunctival|intracameral)\b|\bpo\b|\bdrops\b",
    "duration": r"for \d+\s+(?:days?|weeks?|months?)|for (?:one|two|three|four|five|six|a) (?:days?|weeks?|months?)|until [a-z]+(?: [a-z]+)?",
    "condition": r"\bif\b[^.;,]{0,40}|\bwhen\b[^.;,]{0,30}|\bunless\b[^.;,]{0,30}",
    "taper": r"tapering|taper\w*|then\s+(?:\d|once|twice|every)[^.;]{0,25}|step(?:ping)? down|decreas\w+",
}
_NUMWORD = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "a": "1"}
_IMG_SKIP = set("""a an the in of on at is are was were has have had with and or we i you it this that there here shows show showed see
    seeing seen today todays today's visit current od os ou right left eye eyes both oct scan photo photos optical coherence
    tomography image images of for to also still some any""".split())
_IMG_NEG = re.compile(r"\b(no|not|without|absent|negative|free of|resolved|clear of|none|nor|zero)\b", re.I)


def _rx_attrs(f) -> dict[str, frozenset]:
    """What a prescription says, one canonical set per clinically meaningful attribute. An attribute not said is an EMPTY set
    (unknown), never a default: "timolol" does not become "timolol 0.5%"."""
    text = f"{(f.medication.sig if f.medication else None) or ''} {f.text}".lower()
    out = {name: frozenset(re.sub(r"\s+", "", m) if name == "strength" else _canon(m) for m in re.findall(pat, text))
           for name, pat in _ATTRS.items() if name != "taper" and name != "condition"}
    out["taper"] = frozenset(m.strip() for m in re.findall(_ATTRS["taper"], text))
    out["condition"] = frozenset(re.sub(r"\s+", " ", m).strip() for m in re.findall(_ATTRS["condition"], text))
    freq = {name for name, pat in _SIGS if re.search(pat, text)}
    if freq & {"qhs", "qam", "bid", "tid", "qid"}:
        freq.discard("qd")                      # "once daily at bedtime" is "nightly"
    out["frequency"] = frozenset(freq)
    return out


def _canon(m: str) -> str:
    m = re.sub(r"\s+", " ", m.strip())
    for w, n in _NUMWORD.items():
        m = re.sub(rf"^{w}\b", n, m)
    return re.sub(r"\bdrops?\b", "drop", re.sub(r"\bby mouth\b|\boral(?:ly)?\b|\bpo\b", "oral", m))


def _content(f) -> tuple[bool, frozenset]:
    """(says it is absent, the finding words) of an imaging statement."""
    text = re.sub(r"'s\b", "", (f.value or f.text).lower())
    neg = bool(_IMG_NEG.search(text))
    words = {re.sub(r"s$", "", w) for w in re.findall(r"[a-z']+", text)} - _IMG_SKIP - {"no", "not", "without", "absent", "negative"}
    return neg, frozenset(w for w in words if len(w) > 2)


def _relation(p, f) -> str:
    """How statement `f` relates to an earlier one `p` of the same event (same kind, name, overlapping eye):
    repeat (same claim, or `f` says less), refine (`f` adds detail `p` lacks), conflict (they differ on something they both
    say, or each adds something the other lacks), distinct (another finding of the same study)."""
    if f.category == "imaging_interpretation":
        (pn, pw), (fn, fw) = _content(p), _content(f)
        if pw and fw and not (pw & fw):
            return "distinct"                   # another finding of the same study
        return "repeat" if pn == fn else "conflict"
    if f.category in RX:
        pa = "stop" if p.medication.action == "stop" else "use"
        fa = "stop" if f.medication.action == "stop" else "use"
        if pa != fa:
            return "conflict"
        pe, fe = p.eye, f.eye
        if pe != fe and None not in (pe, fe):
            return "conflict"                   # one eye vs both eyes: the eye coverage differs
        more_f = more_p = False
        if pe != fe:
            more_f, more_p = pe is None, fe is None
        pa_, fa_ = _rx_attrs(p), _rx_attrs(f)
        for k in pa_:
            if pa_[k] and fa_[k]:
                if pa_[k] != fa_[k]:
                    return "conflict"
            elif pa_[k] or fa_[k]:
                if k in ("condition", "taper", "duration"):
                    return "conflict"               # whether / when it is taken changes: not "more detail"
                more_f, more_p = more_f or bool(fa_[k]), more_p or bool(pa_[k])
        if more_f and more_p:
            return "conflict"
        return "refine" if more_f else "repeat"
    return "repeat"


def eligible(f) -> bool:
    return _eligible_kinds(f)


_GATED = ("procedure", "imaging_interpretation", "prescription", "order")


def carry_over(B):
    """Identity warnings are remembered by the session (B.registry: id -> words), apart from the transcript. A warning whose words
    are no longer derivable (a higher revision replaced them, a correction hid them, the cache was rebuilt) stays a hold, with
    its recorded decision: it covers the whole visit (its scope is unknown now), so gate() joins everything actionable to it."""
    have = {h.id for h in B.holds if h.kind == "patient"}
    for hid, rec in B.registry.items():
        if hid in have:
            continue
        q = rec.get("quote", "")
        issue = B.issue("uncertain", True, "A statement that put the patient's identity in doubt was in this visit (said: \"" + q + "\"), "
                        "but those words were revised or removed since. The doubt is kept until a physician resolves it. Nothing actionable "
                        "of this visit is billed, ordered, prescribed or signed meanwhile.", field="ambient.identity", facts=[], evidence=[])
        B.holds.append(Hold("patient", ((-1, -1), 10 ** 9), [], issue, id=hid, quote=q, orphan=True))


def gate(B):
    """While a patient hold is open, every billable or actionable physician statement made AFTER the warning is held with it: the
    doubt covers the visit, not just the sentences before it. It joins EVERY open patient hold, so resolving one of several
    warnings never frees what another still holds."""
    open_ = [h for h in B.holds if h.open and h.kind == "patient"]
    for f in B.facts:
        if f.source != "physician_statement" or f.category not in _GATED or f.status not in ("active", "contradicted"):
            continue
        if f.category == "prescription" and f.medication is None:
            continue
        mine = [h for h in open_ if B.pos[f.id] >= h.pos[0]]
        if not mine or (f.status == "contradicted" and all(f in h.facts for h in mine)):
            continue
        if f.status == "contradicted" and not any(f in h.facts for h in B.holds if h.open):
            continue                              # held for another reason (eye, scope...): leave that to its own hold
        for h in mine:
            if f in h.facts:
                continue
            if f.status == "active":
                _join(h, f, "the patient is in doubt")
                f.status = "contradicted"
            else:
                h.facts.append(f)
                h.issue.fact_ids.append(f.id)


def apply_resolutions(B):
    """Apply the explicit physician actions (B.resolutions, validated by AmbientSession.resolve_identity) to the patient holds with
    the same id. A record whose hold no longer exists (the words changed) matches nothing. "Wrong patient" is sticky."""
    for h in B.holds:
        if h.kind != "patient" or not h.open:
            continue
        recs = [r for r in B.resolutions if r.get("hold_id") == h.id]
        if not recs:
            continue
        wrong = next((r for r in recs if r["action"] == "confirm_wrong_patient"), None)
        if wrong is not None:
            h.wrong_confirmed, h.resolution = True, wrong
            h.issue.message += f" The physician confirmed this was the wrong patient (user {wrong['user_id']}): nothing here may be used."
            continue
        r = recs[0]
        for f in h.facts:
            if f.status == "contradicted" and not any(o is not h and o.open and f in o.facts for o in B.holds):
                f.status = "active"
                f.notes.append("released by an explicit physician identity resolution")
        h.resolution = r
        _close(h, f"the physician (user {r['user_id']}) confirmed the right patient at {r['at']}.")


def identity_state(B):
    from .contracts import IdentityHold, IdentityState
    holds, seen = [], set()
    for h in B.holds:
        if h.kind != "patient" or h.id in seen:           # the same words twice in one segment are one hold
            continue
        seen.add(h.id)
        st = "wrong_patient_confirmed" if h.wrong_confirmed else ("open" if h.open else "resolved")
        r = h.resolution or {}
        holds.append(IdentityHold(
            id=h.id, status=st, warning_quote=h.quote, spoken_evidence=list(h.spoken), fact_ids=[f.id for f in h.facts],
            explanation=("Spoken statements about the patient are evidence only and do not release this. A physician must resolve it "
                         "with an explicit identity action; until then nothing held here is billed, ordered, prescribed or signed.")
            if st == "open" else ("Confirmed wrong patient: nothing here may be used." if h.wrong_confirmed else "Resolved by a physician."),
            resolution=r.get("action"), resolved_by=r.get("user_id"), resolved_at=r.get("at"), warning_in_transcript=not h.orphan))
    return IdentityState(version=getattr(B, "identity_version", 0), holds=holds, signing_blocked=any(x.status != "resolved" for x in holds))


def _eligible_kinds(f) -> bool:
    return f.source == "physician_statement" and (f.category in ("procedure", "imaging_interpretation", "order") or (
        f.category in RX and f.medication is not None and f.medication.action in ("start", "continue", "change", "stop")))


def _addresses(h: Hold, f) -> bool:
    """May this spoken correction settle the dispute? Only if it states every attribute the held statements disagree on (a bare
    "actually, start latanoprost OD" does not say which frequency was meant). An imaging statement that touches the dispute
    always states its polarity."""
    if f.category not in RX:
        return True
    held = h.facts
    fa = _rx_attrs(f)
    for k in fa:
        if len({_rx_attrs(p)[k] for p in held}) > 1 and not fa[k]:
            return False
    if len({p.eye for p in held}) > 1 and f.eye is None:
        return False
    return True


def _take_evidence(f, others):
    """f keeps the evidence of every statement it replaces (history stays auditable), theirs first."""
    got = []
    for p in others:
        got += [e for e in p.evidence if e not in got]
    f.evidence = got + [e for e in f.evidence if e not in got]


def _join(h: Hold, f, why: str):
    f.status = "contradicted"
    f.notes.append(f"held with the open question above: {why}")
    h.facts.append(f)
    h.issue.fact_ids.append(f.id)
    h.issue.evidence = h.issue.evidence + [e for e in f.evidence if e not in h.issue.evidence]


def _close(h: Hold, text: str):
    h.open = False
    h.issue.blocking = False
    h.issue.message += " Resolved: " + text


def merge_repeats(B):
    """One event, however often it is mentioned, and every statement compared with EVERY earlier one of the same event
    (kind, name, overlapping eye). In position order, for each physician statement of a procedure, order, study result or
    prescription:
    1. an open dispute about this event takes it in (status contradicted, evidence attached): repeating one side of a conflict
       does not settle it. A spoken correction ("actually ...") restating the event is an explicit resolution: the held
       statements are superseded (kept as history), this one is used, the issue is closed (no longer blocking);
    2. else it is compared with all earlier statements of the event: a repeat becomes evidence of the first (one billing
       line); a refinement replaces a less detailed statement; a different finding of one study is kept alongside; a conflict
       (the same finding with and without "no", a different strength, frequency, route, duration, condition, eye coverage or
       start vs stop) opens a dispute holding all the statements involved, unless this one is a spoken correction, which
       replaces the conflicting ones;
    3. procedures and orders also ask for clarification when a mention says it is another one ("a second injection", "again"),
       when another drug was given in the same eye, or when both eyes overlap one eye."""
    seen: dict[tuple, list] = {}
    for f in list(B.facts):
        if f.status != "active" or not _eligible_kinds(f):
            continue
        rx = f.category in RX
        h = next((h for h in B.holds if h.open and B.rank(f) > h.pos and _touches(h, f)), None)
        if h is not None:
            if h.kind == "patient":
                _join(h, f, "the patient may be wrong")
            elif _cued(B, f) and _addresses(h, f):
                _take_evidence(f, h.facts)
                for p in h.facts:
                    if p.status == "contradicted":
                        p.status, p.superseded_by = "superseded", f.id
                f.notes.append("settles the open question (spoken correction)")
                _close(h, f"the physician corrected it with \"{f.text.strip(' .')}\".")
            else:
                _join(h, f, "repeating one side, or a correction that leaves the disputed detail unsaid, does not resolve it")
            continue
        k = ("rx" if rx else f.category, _ident(f), None if rx else f.temporality, None if rx else f.certainty)
        prior = [p for p in seen.get(k, []) if p.status == "active"]
        if rx or f.category == "imaging_interpretation":
            hits = [p for p in prior if (_eye_hit(p.eye, f.eye) if rx else p.eye == f.eye)]
            rels = [(p, _relation(p, f)) for p in hits]
            conflicts = [p for p, r in rels if r == "conflict"]
            if conflicts:
                if _cued(B, f):
                    _take_evidence(f, conflicts)
                    for p in conflicts:
                        p.status, p.superseded_by = "superseded", f.id
                        f.notes.append(f"replaces the earlier \"{p.text.strip(' .')}\" (spoken correction)")
                    seen[k].append(f)
                else:
                    what = "an imaging result" if f.category == "imaging_interpretation" else "a prescription"
                    for p in conflicts + [f]:
                        p.status = "contradicted"
                    issue = B.issue("contradiction", True, "Statements disagree about " + what + ": " + "; ".join(
                        f"\"{p.text.strip(' .')}\"" for p in conflicts + [f]) + ". All are kept as evidence; none is used until "
                        "the physician says which is right (repeating one of them does not settle it).",
                        field=B.field_of(conflicts[0]), facts=conflicts + [f])
                    B.holds.append(Hold("conflict", B.rank(f), conflicts + [f], issue))
                continue
            repeat = next((p for p, r in rels if r == "repeat"), None)
            refine = [p for p, r in rels if r == "refine"]
            if repeat is not None:
                repeat.evidence = repeat.evidence + [e for e in f.evidence if e not in repeat.evidence]
                repeat.notes.append(f"mentioned again: \"{f.text.strip(' .')}\" (same event)")
                f.status, f.superseded_by = "superseded", repeat.id
                f.notes.append(f"repeat of {repeat.id}: the same event, kept as evidence of it")
            elif refine:
                _take_evidence(f, refine)
                for p in refine:
                    p.status, p.superseded_by = "superseded", f.id
                    f.notes.append(f"adds detail to the earlier \"{p.text.strip(' .')}\"")
                seen.setdefault(k, []).append(f)
            else:
                seen.setdefault(k, []).append(f)
            continue
        same = next((p for p in prior if p.eye == f.eye), None)
        overlap = next((p for p in prior if p.eye != f.eye and "OU" in (p.eye, f.eye)), None)
        if same is None and overlap is None:
            seen.setdefault(k, []).append(f)
            continue
        p = same or overlap
        distinct = bool(DISTINCT.search(f.text)) or (same is None)
        drug_differs = _drug(p) != _drug(f) and _drug(p) and _drug(f)
        if drug_differs and _cued(B, f) and f.certainty == "asserted" and not DISTINCT.search(f.text):
            _take_evidence(f, [p])                  # "actually it was Avastin": a spoken correction of the same event
            p.status, p.superseded_by = "superseded", f.id
            f.notes.append(f"replaces the earlier \"{p.text.strip(' .')}\" (spoken correction)")
            seen.setdefault(k, []).append(f)
            continue
        if f.certainty != "asserted" or not (distinct or drug_differs):
            p.evidence = p.evidence + [e for e in f.evidence if e not in p.evidence]
            p.notes.append(f"mentioned again: \"{f.text.strip(' .')}\" (same event, one billing line)")
            f.status, f.superseded_by = "superseded", p.id
            f.notes.append(f"repeat of {p.id}: the same event, kept as evidence of it")
            continue
        why = ("a different drug in the same eye" if drug_differs else "both eyes and one eye" if overlap is not None
               else "said to be another one")
        f.notes.append(f"possible second event ({why})")
        B.issue("uncertain", True, f"\"{f.text.strip(' .')}\" may be a second {f.field} ({why}) rather than a repeat of "
                f"\"{p.text.strip(' .')}\". How many were done? Only the first is suggested for billing.",
                field=B.field_of(f), facts=[f], evidence=f.evidence + p.evidence)


def _drug(f) -> str | None:
    m = L.ANTI_VEGF.search(f.value or "") or L.ANTI_VEGF.search(f.text)
    return m.group(0).lower() if m else None


# --- text for the draft that agrees with the resolved fact -------------------------------------------------------------

def display(B, f) -> str:
    """The wording shown in the plan / assessment / orders for a fact. The physician's own words when they still describe the
    resolved fact; otherwise a plain description built from the resolved fields (the quotation stays in the evidence)."""
    said = L.one_eye(f.text)
    stale = f.id in B.changed or (said in ("OD", "OS") and f.eye in ("OD", "OS", "OU") and said != f.eye)
    if not stale:
        return f.text
    base = f.value or (f.medication.name if f.medication else None) or f.field or f.text
    eye = EYE_WORDS.get(f.eye or "", "")
    when = {"completed": "done today", "planned": "planned", "hypothetical": "possible", "historical": "earlier"}.get(f.temporality, "")
    if f.certainty == "negated":
        when = "not done"
    parts = [str(base), eye, when]
    if f.medication and f.medication.sig:
        parts.insert(1, f.medication.sig)
    return ", ".join(p for p in parts if p)
