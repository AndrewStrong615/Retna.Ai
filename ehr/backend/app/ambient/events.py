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
import re
from dataclasses import dataclass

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
WRONG_PATIENT = re.compile(r"\bwrong (?:patient|chart|person|record|file)\b|\b(?:for|about|on) (?:a |an |the )?(?:different|another|other|wrong) "
                           r"(?:patient|person|chart)\b|\bnot (?:this|my|the) (?:patient|chart)\b|\bmix(?:ed|ing)? up (?:the |two )?(?:patients?|charts?)\b", re.I)
WITHDRAW = re.compile(
    r"\b(?:ignore|disregard|scratch|strike|forget|never ?mind)\b(?: (?:that|it|this|what i (?:just )?said|my last(?: statement)?|the last one))?|"
    r"\b(?:we|i)\s+(?:did not|didn'?t|never|haven'?t|have not)\s+(?:actually\s+)?(?:do|did|perform|give|inject|order|start|get|take|have)\s+" + _REF + r"\b|"
    r"\b" + _REF + r"\s+(?:was|is|got|has been|had been)\s+(?:canceled|cancelled|called off|aborted|wrong|incorrect|a mistake|not (?:right|true|done|correct))|"
    r"\b(?:we )?decided against\s+" + _REF + r"\b|\bwe(?:'re| are) not (?:doing|going to do)\s+" + _REF + r"\b", re.I)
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
        if re.search(r"\d", sent) and not re.search(r"(?:19|20)\d\d|\d+\s+(?:days?|weeks?|months?|years?)", sent):
            continue                                            # a measurement or dose, not a correction
        if WRONG_PATIENT.search(low):
            out.append(Correction("wrong_patient", a, b, cue=cue))
        elif UNCLEAR_SCOPE.search(low) and WITHDRAW.search(low):
            out.append(Correction("unclear", a, b, cue=cue))
        elif HISTORY_FIX.search(low):
            out.append(Correction("to_history", a, b, eye=eye, hint=hint, cue=cue))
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


def _cands(B, u, key, corr: Correction):
    """Active physician statements before the correction, restricted by what the correction names (a kind of event, an eye)."""
    out = []
    for f in B.facts:
        if f.status != "active" or f.source != "physician_statement":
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
    old.status, old.superseded_by = "superseded", new.id
    B.facts.append(new)
    B.fact_speaker[new.id] = B.fact_speaker.get(old.id)
    B.fact_utt[new.id] = B.fact_utt.get(old.id)          # the ORIGINAL words (billing re-reads them)
    B.pos[new.id] = key
    B.changed.add(new.id)
    return new


def _at_risk(B, u, facts, window=2 * NEAR_UTTERANCES, cats=("procedure", "imaging_interpretation")):
    """Facts a correction that could not be resolved may have been about: the ones it could reach and any billable event
    (procedure, study) of the last few statements. Exam findings stay: blanking them would lose true findings."""
    near = [f for f in B.facts if f.status == "active" and f.source == "physician_statement" and f.category in cats
            and (window is None or u.index - B.pos[f.id][0] <= window)]
    return list({f.id: f for f in list(facts) + near}.values())


def _hold(B, facts, kind, message, u, corr: Correction):
    """Unresolved: keep every candidate untouched in the output, mark it contradicted (out of the note, billing and plan) and
    ask the physician. The correction's words and the original quotations are both attached."""
    for f in facts:
        if f.status == "active":
            f.status = "contradicted"
            f.notes.append("held: " + message)
            f.evidence = f.evidence + B.ev(u, corr.a, corr.b)       # the correction stays with what it put in doubt
    what = ("Nothing was changed or billed for: " + "; ".join(f"\"{f.text.strip(' .')}\"" for f in facts[:4]) + ".") if facts \
        else "There is nothing earlier to hold, but the whole note needs a check."
    B.issue(kind, True, f"{message} (said: \"{_quote(u, corr.a, corr.b)}\"). {what} Say what was meant.",
            field=B.field_of(facts[0]) if facts else "ambient.correction", facts=facts,
            evidence=B.ev(u, corr.a, corr.b) + [e for f in facts for e in f.evidence])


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
                  f"The {speaker} said this may be the wrong patient. Nothing was moved to another chart; the earlier statements "
                  "are held and the whole note needs a check", u, corr)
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


# --- repeated and conflicting mentions of one event -----------------------------------------------------------------------

_SIGS = [("qhs", r"nightly|at bedtime|every (?:night|evening)|each night|at night|qhs|before bed"),
         ("qam", r"every morning|each morning|in the morning|qam"),
         ("bid", r"twice (?:a |per )?(?:day|daily)|two times (?:a |per )?(?:day|daily)|\bbid\b|every (?:12|twelve) hours"),
         ("tid", r"three times (?:a |per )?(?:day|daily)|\btid\b"), ("qid", r"four times (?:a |per )?(?:day|daily)|\bqid\b"),
         ("qd", r"once (?:a |per )?(?:day|daily)|every day|\bdaily\b|\bqd\b|one time (?:a )?day")]
_IMG_SKIP = set("""a an the in of on at is are was were has have had with and or we i you it this that there here shows show showed see
    seeing seen today todays today's visit current od os ou right left eye eyes both oct scan photo photos optical coherence
    tomography image images of for to also still some any""".split())
_IMG_NEG = re.compile(r"\b(no|not|without|absent|negative|free of|resolved|clear of|none|nor|zero)\b", re.I)


def _sig_key(f) -> frozenset:
    """Frequency / dose / duration of a prescription in canonical tokens, so "nightly" = "at bedtime" but != "twice daily"."""
    sig = f"{(f.medication.sig if f.medication else None) or ''} {f.text}".lower()      # the sig field AND the words around it
    out = {name for name, pat in _SIGS if re.search(pat, sig)}
    if out & {"qhs", "qam", "bid", "tid", "qid"}:
        out.discard("qd")                       # "once daily at bedtime" is "nightly"
    out |= {re.sub(r"\s+", " ", m).replace("one", "1").replace("two", "2") for m in re.findall(r"(?:\d+|one|two|three)\s+drops?", sig)}
    out |= {m for m in re.findall(r"for \w+ (?:days?|weeks?|months?)", sig)}
    own = ((f.medication.sig if f.medication else None) or "").strip().lower()
    return frozenset(out or ({own} if own else set()))


def _content(f) -> tuple[bool, frozenset]:
    """(says it is absent, the finding words) of an imaging statement."""
    text = re.sub(r"'s\b", "", (f.value or f.text).lower())
    neg = bool(_IMG_NEG.search(text))
    words = {re.sub(r"s$", "", w) for w in re.findall(r"[a-z']+", text)} - _IMG_SKIP - {"no", "not", "without", "absent", "negative"}
    return neg, frozenset(w for w in words if len(w) > 2)


def _relation(p, f) -> str:
    """How a later statement `f` relates to an earlier, active one `p` of the same event: repeat | refine | conflict | distinct."""
    if f.category == "imaging_interpretation":
        (pn, pw), (fn, fw) = _content(p), _content(f)
        if not (pw & fw) and pw and fw:
            return "distinct"                   # another finding of the same study
        return "repeat" if pn == fn else "conflict"
    if f.category in RX:
        pa = "stop" if p.medication.action == "stop" else "use"
        fa = "stop" if f.medication.action == "stop" else "use"
        if pa != fa:
            return "conflict"
        ps, fs = _sig_key(p), _sig_key(f)
        if ps == fs:
            return "repeat"
        if not fs:
            return "repeat"
        return "refine" if not ps else "conflict"
    return "repeat"


def merge_repeats(B):
    """One event, however often it is mentioned. Same physician, kind, name, eye, time and certainty = the same event:
    the later mention becomes supporting evidence of the first (status superseded, evidence moved). What it compares:
    - procedures, orders: a mention that says it is another one ("a second injection", "again"), a different drug in the same
      eye, or both eyes overlapping one eye, makes the number of events unknown: that mention is held for clarification;
    - imaging results: same finding said again = repeat; a different finding of the same study = both kept; the same finding
      with and without "no" = a CONTRADICTION: both held;
    - prescriptions: same drug, eye, action, frequency / dose = repeat; a detail added later refines the earlier; a different
      frequency or dose, or start vs stop = a CONFLICT: both held, the prescription is not drafted.
    A later spoken correction ("actually ...") REPLACES the earlier statement in a conflict instead of holding both."""
    seen: dict[tuple, list] = {}
    for f in B.facts:
        if f.status != "active" or f.source != "physician_statement":
            continue
        rx = f.category in RX
        if rx and not (f.medication and f.medication.action in ("start", "continue", "change", "stop")):
            continue
        if not rx and f.category not in ("procedure", "imaging_interpretation", "order"):
            continue
        k = ("rx" if rx else f.category, _ident(f), None if rx else f.temporality, None if rx else f.certainty)
        prior = [p for p in seen.get(k, []) if p.status == "active"]
        if rx or f.category == "imaging_interpretation":
            hit = [p for p in prior if (_eye_hit(p.eye, f.eye) if rx else p.eye == f.eye)]
            same, overlap = (hit[0] if hit else None), None
        else:
            same = next((p for p in prior if p.eye == f.eye), None)
            overlap = next((p for p in prior if p.eye != f.eye and "OU" in (p.eye, f.eye)), None)
        if same is None and overlap is None:
            seen.setdefault(k, []).append(f)
            continue
        p = same or overlap
        rel = _relation(p, f) if same is not None else "repeat"
        if rel == "distinct":
            seen[k].append(f)
            continue
        if rel == "refine":                     # the later one adds detail (a frequency): keep the specific one
            p.status, p.superseded_by = "superseded", f.id
            f.evidence = p.evidence + [e for e in f.evidence if e not in p.evidence]
            f.notes.append(f"adds detail to the earlier \"{p.text.strip(' .')}\"")
            seen[k].append(f)
            continue
        if rel == "conflict":
            if _cued(B, f):
                p.status, p.superseded_by = "superseded", f.id
                f.evidence = p.evidence + [e for e in f.evidence if e not in p.evidence]
                f.notes.append(f"replaces the earlier \"{p.text.strip(' .')}\" (spoken correction)")
                seen[k].append(f)
            else:
                p.status = f.status = "contradicted"
                what = "an imaging result" if f.category == "imaging_interpretation" else "a prescription"
                B.issue("contradiction", True, f"Two statements disagree about {what}: \"{p.text.strip(' .')}\" and \"{f.text.strip(' .')}\". "
                        "Both are kept as evidence; neither is used until the physician says which is right.",
                        field=B.field_of(p), facts=[p, f])
            continue
        distinct = bool(DISTINCT.search(f.text)) or (same is None)
        drug_differs = _drug(p) != _drug(f) and _drug(p) and _drug(f)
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
