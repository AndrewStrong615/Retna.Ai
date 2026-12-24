"""Facts from every utterance -> one consistent draft.

Cross-utterance work happens here, never inside an extractor:
- attribution: the source of a fact comes ONLY from the segment's speaker label (unknown stays unattributed);
- "Now the left eye." gives an eye to later physician findings that name none (within FOCUS_MS);
- spoken corrections ("Actually, that was the left eye" / an utterance opening with "sorry ...") supersede the
  speaker's previous fact on the same thing; superseded facts stay in the output for audit;
- a bare "no"/"yes" from the patient answers the physician's question about symptoms just before it;
- contradictions (two values for one exam field, measurements against the technician's values, two follow-up
  intervals, a symptom said for different eyes) are listed and the field is NOT filled;
- physician-entered fields are kept as typed;
- the ScribeResult-compatible draft is built only from active physician statements about today, and then reviewed by
  the existing scribe.review() / scribe.check() exactly like a dictation draft.
"""
import re

from .. import coverage, refraction, scribe
from . import events
from . import lexicon as L
from . import safety as S
from .contracts import AmbientDraft, EvidenceRef, Fact, Ignored, Issue, MedicationDetail, Processing, QuarantinedFact, Sections
from .rules import Extraction
from .transcript import Utterance, segment_quote

FOCUS_MS = 120000
ADDITIVE = re.compile(r"\b(also|as well|in addition|additionally|plus)\b", re.I)
SOURCE = {"physician": "physician_statement", "patient": "patient_reported", "technician": "technician_reported",
          "nurse": "nurse_reported",
          "family": "family_reported", "interpreter": "interpreter_reported", "other": "other_reported", "unknown": "unattributed"}
CLINICAL = {"exam_finding", "measurement", "imaging_interpretation", "assessment", "order", "prescription", "procedure",
            "follow_up", "patient_instruction"}
EYE_BOUND = {"exam_finding", "measurement", "procedure", "prescription", "order", "imaging_interpretation"}
ORAL = {"doxycycline", "metformin", "insulin", "tamsulosin", "hydroxychloroquine", "prednisone", "fish oil", "AREDS2 vitamins"}
EXAM_FIELDS = set(scribe.Exam.model_fields)
# categories that only the physician's own words put in the note; anyone else's become "reported_for_confirmation"
REPORTED_ONLY = {"exam_finding", "imaging_interpretation", "assessment", "order", "prescription", "procedure",
                 "follow_up", "patient_instruction"}


def _ev(u: Utterance, a: int, b: int) -> list[EvidenceRef]:
    return [EvidenceRef(segment_id=s.id, quote=q, speaker=s.speaker, start_ms=s.start_ms, end_ms=s.end_ms)
            for s, q in segment_quote(u, a, b)]


def _norm(v: str | None) -> str:
    return re.sub(r"[^a-z0-9+/.]+", " ", (v or "").lower()).strip()


class Builder:
    def __init__(self, context, disputed=()):
        self.ctx = context
        self.facts: list[Fact] = []
        self.issues: list[Issue] = []
        self.fact_speaker: dict[str, str] = {}
        self.fact_utt: dict[str, Utterance] = {}
        self.blocked: set[str] = set()       # Exam fields not filled because of a contradiction
        self.combined: dict[str, str] = {}   # Exam fields built from a finding plus an "also" addition
        self.order: dict[str, int] = {}
        self.pos: dict[str, tuple[int, int]] = {}   # fact id -> (utterance index, start of its sentence): "before / after"
        self.changed: set[str] = set()       # facts whose resolved state no longer matches their quotation (events.display)
        self.disputed: set[str] = set(disputed)
        self.encounter_id = ""
        self.registry: dict[str, dict] = {}    # identity warnings the session remembers apart from the transcript
        self.identity_version = 0
        self.resolutions: list[dict] = []     # explicit identity resolutions made through AmbientSession.resolve_identity
        self.holds: list = []                # open disputes about events (events.Hold): they outlive repetition   # segment ids sent twice with different words: nothing from them is billed

    def ev(self, u, a, b):
        return _ev(u, a, b)

    def field_of(self, f):
        return _scribe_field(f)

    def issue(self, kind, blocking, message, field=None, facts=(), evidence=None):
        iid = f"{kind}:{field or '-'}:{'+'.join(f.id for f in facts) or len(self.issues)}"
        ev = evidence if evidence is not None else [e for f in facts for e in f.evidence]
        issue = Issue(id=iid, kind=kind, blocking=blocking, field=field, fact_ids=[f.id for f in facts], message=message, evidence=ev)
        self.issues.append(issue)
        return issue

    def add(self, f: Fact, speaker: str, u: Utterance, span=None):
        """`span` = where the extractor found the words; without it the first occurrence of the text is used."""
        self.order[f.id] = len(self.facts)
        self.facts.append(f)
        self.fact_speaker[f.id] = speaker
        self.fact_utt[f.id] = u
        a, b = span if span else ((i := u.text.find(f.text)), i + len(f.text))
        self.pos[f.id] = (u.index, S.sentence_span(u.text, a, b)[0] if a >= 0 else 0)

    def rank(self, f: Fact):
        """Strict order of statements, also for identical words said twice in one sentence-start."""
        return (self.pos[f.id], self.order[f.id])

    def active(self, cat=None):
        return [f for f in self.facts if f.status != "superseded" and (cat is None or f.category == cat)]


def build(utts: list[tuple[Utterance, Extraction]], context, processing: Processing, ignored: list[Ignored],
          encounter_id: str, transcript_notes: list[dict] = (), resolutions: list[dict] = (),
          registry: dict | None = None, identity_version: int = 0) -> AmbientDraft:
    B = Builder(context, [n["segment_id"] for n in transcript_notes if n["kind"] == "conflict"])
    B.encounter_id = encounter_id
    B.resolutions = [dict(r) for r in resolutions]
    B.registry = {k: dict(v) for k, v in (registry or {}).items()}
    B.identity_version = identity_version
    quarantined: list[QuarantinedFact] = []
    focus = None                    # (eye, ms, evidence, text)
    pending_q = None                # (terms, evidence, utterance index)
    ignored = list(ignored)
    for u, ex in utts:
        sp = u.speaker
        sig = ex.signals
        any_out = bool(ex.facts) or any([sig.question_terms, sig.answer, sig.focus_eye, sig.eye_correction])
        # --- a bare answer to the physician's (or technician's) symptom question
        if sig.answer and pending_q and u.index - pending_q[2] <= 2 and sp in ("patient", "family", "interpreter", "unknown"):
            terms, qev, _ = pending_q
            aev = _ev(u, 0, len(u.text))
            for t in terms:
                f = Fact(id=f"symptom:{u.pieces[0].segment.id}:{t.replace(' ', '_')}", category="symptom", field=t, value=t,
                         text=f"{t}: \"{u.text.strip()}\"", source=SOURCE[sp], attribution_reliable=sp != "unknown",
                         certainty="negated" if sig.answer == "no" else "asserted", temporality="current",
                         evidence=qev + aev, notes=["answer to the question just before it"])
                B.add(f, sp, u)
            pending_q = None
        if sig.question_terms:
            pending_q = (sig.question_terms, _ev(u, *sig.question_span), u.index)
        if sig.focus_eye and sp == "physician":
            focus = (sig.focus_eye, u.end_ms or u.start_ms, _ev(u, *sig.focus_span), u.text[sig.focus_span[0]:sig.focus_span[1]])
        for qi, q in enumerate(getattr(ex, "quarantined", []) or []):
            qf = QuarantinedFact(id=f"quarantined:{u.pieces[0].segment.id}:{qi}", category=q["category"], field=q.get("field"),
                                 value=q.get("value"), eye=q.get("eye"), certainty=q.get("certainty"),
                                 temporality=q.get("temporality"), reasons=q["reasons"], evidence=_ev(u, q["a"], q["b"]))
            quarantined.append(qf)
            what = q.get("field") or q["category"]
            B.issue("unsupported_fact", True, f"The AI draft claimed {what} = \"{q.get('value')}\"" +
                    (f" ({q.get('eye')})" if q.get("eye") else "") + f", but the quoted words do not support it "
                    f"({'; '.join(q['reasons'])}). Not added; check the transcript.", field=f"ambient.{qf.id}",
                    evidence=qf.evidence)
        counts: dict[str, int] = {}
        for rf in ex.facts:
            k = counts.get(rf.category, 0)
            counts[rf.category] = k + 1
            source = SOURCE[sp]
            if sp == "physician" and rf.reported:
                source = "patient_reported"
            notes = list(rf.notes)
            ev = _ev(u, rf.a, rf.b)
            eye = rf.eye
            if rf.category == "exam_finding" and eye is None and rf.field != "eom" and sp == "physician" and focus:
                t = u.start_ms
                if t is None or focus[1] is None or t - focus[1] <= FOCUS_MS:
                    eye = focus[0]
                    notes.append(f"eye taken from the earlier words \"{focus[3]}\"")
                    ev = ev + focus[2]
            fld = rf.field
            if rf.category == "exam_finding" and fld != "eom":
                fld = f"{rf.field}_{eye.lower()}" if eye in ("OD", "OS") else (f"{rf.field}_ou" if eye == "OU" else rf.field)
            med = MedicationDetail(**rf.med) if rf.med else None
            f = Fact(id=f"{rf.category}:{u.pieces[0].segment.id}:{k}", category=rf.category, field=fld, text=rf.text.strip(),
                     value=rf.value, eye=eye, source=source, attribution_reliable=sp != "unknown", certainty=rf.certainty,
                     temporality=rf.temporality, medication=med, evidence=ev, notes=notes)
            if u.incomplete:
                f.notes.append("sentence was not finished")
            # the legacy "same speaker corrects the one before" shortcut is for findings and symptoms; the events a clinic bills or
            # prescribes are reconciled as a group by events.merge_repeats (a correction must say WHAT it settles)
            if sig.corrects_previous and sp != "unknown" and not events.eligible(f) \
                    and not (f.certainty == "negated" and f.category in ("procedure", "order", "prescription")):
                prev = _previous_same(B, f, sp)
                if prev is not None:
                    prev.status, prev.superseded_by = "superseded", f.id
                    f.notes.append(f"replaces the earlier \"{prev.text}\" (spoken correction)")
            B.add(f, sp, u, span=(rf.a, rf.b))
        # corrections and withdrawals ("sorry, the left eye", "that was canceled"): found in the words, applied to the
        # event they are about (events.py), after this utterance's own facts exist so an earlier sentence can be the target
        corrs = events.detect(u.text, [(rf.a, rf.b) for rf in ex.facts])
        if sig.eye_correction and not any(c.kind in ("eye", "flip", "not_eye") for c in corrs) \
                and sig.eye_correction not in L.split_eyes(u.text)[1]:
            corrs.append(events.Correction("eye", 0, len(u.text), eye=sig.eye_correction, cue=True))     # provider's signal
        if corrs:
            events.apply(B, u, sp, corrs)
        if not any_out:
            ignored += [Ignored(segment_id=p.segment.id, reason="no_clinical_content") for p in u.pieces]
    for n in transcript_notes:
        if n["kind"] == "conflict":
            B.issue("transcript_revision", True, f"Segment {n['segment_id']} was sent twice as revision {n.get('revision')} "
                    "with different words (or without a revision after a versioned copy); the first copy is kept. "
                    "Check this part of the transcript.", field=f"ambient.segment.{n['segment_id']}")
        elif n["kind"] == "restored_without_safety_state":
            B.issue("transcript_revision", True, f"This session was restored from an older snapshot (schema {n.get('version')}) "
                    "that did not keep transcript revision conflicts or corrections. Any conflict it held is no longer "
                    "visible: compare the transcript with the source before signing.", field="ambient.transcript")
        elif n["kind"] == "unversioned_replacement":
            B.issue("transcript_revision", False, f"Segment {n['segment_id']} was replaced without a revision number; the copy "
                    "that arrived last is used.", field=f"ambient.segment.{n['segment_id']}")
    events.reversals(B)
    events.merge_repeats(B)
    events.carry_over(B)                 # warnings the transcript no longer shows stay holds (stored apart from it)
    events.gate(B)                       # nothing actionable stays live while the patient is in doubt
    events.apply_resolutions(B)          # ...until a physician's explicit action (never spoken words) says otherwise
    _quality_issues(B, utts)
    _contradictions(B)
    _omissions(B)
    result, transcript = _scribe_result(B, utts)
    baseline = dict(context.baseline)
    # Physician words only: a patient saying "I take ..." is not an instruction. Unidentified speech counts, to be safe.
    review = scribe.review(result, transcript, baseline, spoken="\n".join(u.text for u, _ in utts if u.speaker in ("physician", "unknown")),
                           flagged=[i.message for i in B.issues if i.blocking])
    lost = {i.field for i in review if i.code == coverage.CODE}
    B.issues = [i for i in B.issues if not (i.kind == "missing" and i.field in lost)]     # "none was stated" would be untrue
    seen = {(i.kind, i.field) for i in review}     # the existing reviewer already raised it: keep its item
    for iss in B.issues:
        mapped = _review_kind(iss)
        fld = iss.field or f"ambient.{iss.id}"
        if mapped and (mapped, fld) not in seen:
            review.append(scribe.ReviewItem(kind=mapped, field=fld, message=iss.message))
            seen.add((mapped, fld))
    result.review = review
    try:
        import datetime as dt
        dos = dt.date.fromisoformat(context.date_of_service) if context.date_of_service else None
        problems = scribe.check(result.billing, dos)
    except ValueError:
        problems = ["date_of_service is not an ISO date"]
    by = {k: [] for k in ("uncertain", "contradiction", "missing", "attribution", "physician_entered_kept")}
    for i in B.issues:
        bucket = {"incomplete": "uncertain", "low_confidence": "uncertain", "laterality": "uncertain",
                  "unsupported_fact": "uncertain", "transcript_revision": "uncertain"}.get(i.kind, i.kind)
        by[bucket].append(i)
    return AmbientDraft(encounter_id=encounter_id, scribe_result=result, problems=problems, facts=B.facts,
                        sections=_sections(B), uncertainties=by["uncertain"], contradictions=by["contradiction"],
                        omissions=by["missing"], attribution=by["attribution"],
                        physician_entered_kept=by["physician_entered_kept"], ignored_segments=ignored,
                        quarantined_facts=quarantined, identity=events.identity_state(B), processing=processing)


def _family(f: Fact) -> str:
    fld = f.field or ""
    if f.category in ("exam_finding", "measurement"):
        return re.sub(r"_(od|os|ou)$", "", fld)
    if f.medication:
        return f.medication.name
    return fld


def _previous_same(B: Builder, f: Fact, sp: str) -> Fact | None:
    for old in reversed(B.facts):
        if old.status == "superseded" or B.fact_speaker.get(old.id) != sp or old.category != f.category:
            continue
        if f.category in ("procedure", "prescription", "order", "imaging_interpretation", "medication") \
                and old.eye in ("OD", "OS") and f.eye in ("OD", "OS") and old.eye != f.eye:
            continue          # a treatment or study in the other eye is another event (a symptom's eye can be self-corrected)
        if _family(old) == _family(f):
            return old
    return None


def _quality_issues(B: Builder, utts):
    for f in B.active():
        reliable_phys = f.source == "physician_statement"
        if not f.attribution_reliable and f.category in CLINICAL:
            B.issue("attribution", True, f"Speaker not identified for \"{f.text}\"; not added to the note. Confirm who said it.",
                    field=f.field, facts=[f])
        elif not f.attribution_reliable:
            B.issue("attribution", False, f"Speaker not identified for \"{f.text}\".", field=f.field, facts=[f])
        elif f.source == "nurse_reported" and f.category in REPORTED_ONLY:
            done = " It is not billed." if f.category == "procedure" else ""
            B.issue("attribution", False, f"Said by the nurse: \"{f.text.rstrip('. ')}\". Not physician-confirmed, so it is not in the "
                    f"exam, assessment or plan.{done} Confirm it if it belongs in the note.", field=f.field, facts=[f])
        if f.category == "exam_finding" and reliable_phys and f.eye is None and f.field != "eom":
            B.issue("laterality", True, f"Eye not stated for \"{f.text}\"; not added to the note.", field=f.field, facts=[f])
        if f.category == "measurement" and f.eye is None and f.temporality == "current":
            B.issue("laterality", True, f"Eye not stated for the measurement \"{f.text}\".", field=f.field, facts=[f])
        if f.certainty == "uncertain" and f.category in CLINICAL and reliable_phys:
            B.issue("uncertain", True, f"Hedged statement: \"{f.text}\". Confirm before signing.", field=_scribe_field(f), facts=[f])
        if "sentence was not finished" in f.notes and f.category in CLINICAL:
            B.issue("incomplete", True, f"Unfinished sentence: \"{f.text}\". Confirm or complete it.", field=_scribe_field(f), facts=[f])
        u = B.fact_utt[f.id]
        if u.low_confidence and f.category in CLINICAL:
            B.issue("low_confidence", True, f"Speech recognition was unsure about \"{f.text}\".", field=_scribe_field(f), facts=[f])


def _scribe_field(f: Fact) -> str | None:
    if f.category == "exam_finding":
        return f.field
    if f.category == "assessment":
        return "assessment_text"
    if f.category in ("order", "procedure", "prescription", "follow_up", "patient_instruction"):
        return "plan_text"
    return f.field


def _exam_targets(f: Fact) -> list[str]:
    if f.field == "eom":
        return ["eom"]
    fam = re.sub(r"_(od|os|ou)$", "", f.field or "")
    if f.eye == "OU":
        return [t for t in (f"{fam}_od", f"{fam}_os") if t in EXAM_FIELDS]
    return [f.field] if f.field in EXAM_FIELDS else []


SIGHT = {"blurred vision", "vision loss", "distortion", "curtain or shadow", "glare or halos", "trouble seeing at night"}
FILLER = set("""my your his her the a an and or but in of on by at is are was i i'm it's you have has had feel feels no not any some all right left both eye eyes new few
    little bit just shadow really still since for from this that the vision sight see seeing blurry afternoon morning evening night friday""".split())


def _complaints(f: Fact) -> list[str]:
    """The complaints we know by name in this symptom, or [] when any other word is left over ("red and swollen")."""
    words = f"{f.value or ''} ; {f.text}"
    names, rest = set(), L.DURATION.sub(" ", words)
    for n, r in L.SYMPTOM_RE:
        if r.search(words):
            names.add("vision" if n in SIGHT else n)
            rest = r.sub(" ", rest)
    if re.search(r"\bdouble\b", words, re.I):
        names, rest = names | {"double vision"}, re.sub(r"\bdouble\b", " ", rest, flags=re.I)
    return sorted(names) if set(re.findall(r"[a-z']+", rest.lower())) <= FILLER else []


def _contradictions(B: Builder):
    # exam fields: two physician values for one field
    by: dict[str, list[Fact]] = {}
    for f in B.active("exam_finding"):
        if f.source == "physician_statement" and f.temporality == "current":
            for t in _exam_targets(f):
                by.setdefault(t, []).append(f)
    B.combined = {}
    for fld, fs in by.items():
        base = [f for f in fs if not ADDITIVE.search(f.text)]
        extra = [f for f in fs if ADDITIVE.search(f.text)]
        if extra and len({_norm(f.value) for f in base}) <= 1:
            # "the left lens ALSO has cortical spokes": an addition to the same field, not a contradiction
            B.combined[fld] = "; ".join(dict.fromkeys(f.value for f in base + extra))
            for f in extra:
                f.notes.append(f"added to {fld} (\"also\")")
            continue
        if len({_norm(f.value) for f in fs}) > 1:
            B.blocked.add(fld)
            vals = "; ".join(f"\"{f.value}\"" for f in fs)
            B.issue("contradiction", True, f"{fld}: two different findings were said ({vals}) without a correction; "
                    "not added to the note. Choose one.", field=fld, facts=fs)
    for fs in by.values():
        for f in fs:
            if all(t in B.blocked for t in _exam_targets(f)):
                f.status = "contradicted"
    # measurements: against each other and against the technician's values on file
    ms: dict[str, list[Fact]] = {}
    for f in B.active("measurement"):
        if f.temporality == "current" and f.eye:
            ms.setdefault(f.field, []).append(f)
    for fld, fs in ms.items():
        vals = {_norm(f.value) for f in fs}
        if len(vals) > 1:
            for f in fs:
                f.status = "contradicted"
            B.issue("contradiction", True, f"{fld}: different values were said ({', '.join(sorted(vals))}).", field=fld, facts=fs)
        on_file = B.ctx.baseline.get(fld)
        if on_file is not None:
            for f in fs:
                if not _same_measure(on_file, f.value):
                    f.status = "contradicted"
                    B.issue("contradiction", True, f"{fld}: technician recorded {on_file}, the conversation says {f.value}. "
                            "The technician's value is kept; confirm which is right.", field=fld, facts=[f])
    # follow-up: two different intervals
    fus = [f for f in B.active("follow_up") if f.temporality == "planned" and f.source == "physician_statement"]
    if len({tuple(v for _, v in L.sr.intervals(f.text)) for f in fus}) > 1:
        for f in fus:
            f.status = "contradicted"
        B.issue("contradiction", True, "Different follow-up intervals were said: " + "; ".join(f"\"{f.text}\"" for f in fus),
                field="follow_up", facts=fus)
    # (prescriptions: one drug said twice with different directions or eyes is decided in events.merge_repeats)
    # symptoms: the same complaint for different eyes, or present and denied
    # Claude's symptoms carry no field. They are told apart ("burning" does not clash with "no discharge") only when every one of them is a
    # complaint we know by name; one unknown wording and they are all compared with each other, as before.
    unnamed = {f.id: _complaints(f) for f in B.active("symptom") if not f.field and f.temporality == "current"}
    unnamed = unnamed if all(unnamed.values()) else {}
    sy: dict[str | None, list[Fact]] = {}
    for f in B.active("symptom"):
        if f.temporality == "current":
            for name in [f.field] if f.field else unnamed.get(f.id, [None]):
                sy.setdefault(name, []).append(f)
    for name, fs in sy.items():
        eyes = {f.eye for f in fs if f.certainty != "negated" and f.eye in ("OD", "OS")}
        if len(eyes) > 1:
            B.issue("contradiction", True, f"{name or 'symptoms'}: reported for different eyes: " + "; ".join(f"\"{f.text}\"" for f in fs),
                    field="chief_complaint", facts=fs)
        certs = {f.certainty for f in fs} - {"uncertain"}
        if certs == {"asserted", "negated"}:
            B.issue("contradiction", False, f"{name or 'symptoms'}: both reported and denied: " + "; ".join(f"\"{f.text}\"" for f in fs),
                    field=f"symptom.{name}", facts=fs)


ACUITY = re.compile(r"(20/\d+|[a-z][a-z -]*?[a-z])\s*([-+]\s*\d|(?:at |@ ?)?\d+ ?(?:ft|feet|foot|m)\.?)?", re.I)


def _acuity(v: str) -> tuple[str, str]:
    """('20/25', '-2'), ('CF', '3 FT'); anything that is not wholly an acuity comes back as it is."""
    m = ACUITY.fullmatch(v)
    if not m:
        return v, ""
    head = m[1] if m[1][0].isdigit() else next((c for c, rx in L.sr.LOW_VA if rx.fullmatch(m[1])), None)
    return (head, m[2] or "") if head else (v, "")


def _same_measure(a, b) -> bool:
    try:
        return abs(float(a) - float(b)) < 1e-9
    except (TypeError, ValueError):
        # one acuity, written two ways: "20/25 -2" on file and "20/25" said, "HM" and "hand motion", "CF 3 FT" and "counting fingers"
        a, b = str(a).strip(), str(b).strip()
        if _norm(a) == _norm(b):
            return True
        (a, _), (b, more_b) = _acuity(a), _acuity(b)
        return _norm(a) == _norm(b) and not more_b        # letters missed that are only in the words are news


# Claude's orders carry no field. An order of the whole patient (or of glasses) has no eye to state, but only when every word of it is one of
# these: any other word ("an OCT and labs") may be about an eye, and the question stays.
_BODY = r"(?:hb|hemoglobin )?a ?1 ?c|blood (?:tests?|work|sugar|count)|labs?|mri|esr|crp|glasses|spectacles?"
NOT_AN_EYE_ORDER = re.compile(rf"^(?=.*\b(?:{_BODY})\b)\W*(?:(?:{_BODY}|please|get|order|check|send|need|write|repeat|let's|we'll|i'll|we|i|will|you|for|to|a|an|"
                              r"the|new|some|your|her|his|from|of|and|primary|doctor|brain|orbits?|prescription|"
                              r"inflammation|today|this week)\b\W*)*$", re.I | re.S)


def _omissions(B: Builder):
    phys = [f for f in B.active() if f.source == "physician_statement"]
    cats = {f.category for f in phys}
    if "assessment" not in cats:
        B.issue("missing", False, "No assessment was stated by the physician.", field="assessment_text")
    if not cats & {"order", "procedure", "prescription", "follow_up", "patient_instruction"} and \
            not any(f.medication and f.medication.action in ("stop", "change") for f in phys):
        B.issue("missing", False, "No plan was stated by the physician.", field="plan_text")
    if "follow_up" not in cats:
        B.issue("missing", False, "No follow-up interval was stated.", field="follow_up")
    if not any(f.category in ("chief_complaint", "symptom") and f.certainty != "negated" for f in B.active()) \
            and not B.ctx.baseline.get("chief_complaint"):       # the technician wrote it down: it is on the chart
        B.issue("missing", False, "No chief complaint or reason for the visit was heard.", field="chief_complaint")
    for f in phys:
        if f.category == "prescription" and f.temporality != "hypothetical":
            if not f.medication.sig:
                B.issue("missing", False, f"{f.medication.name}: frequency/dose not stated.", field=f"medications[{f.medication.name}]", facts=[f])
            if f.eye is None and f.medication.name not in ORAL:
                B.issue("missing", False, f"{f.medication.name}: eye not stated.", field=f"medications[{f.medication.name}]", facts=[f])
        if f.category in ("procedure", "order") and f.temporality in ("planned", "completed") and f.eye is None \
                and f.field not in ("referral", "a1c", "blood work", "labs", "mri", "carotid") \
                and not (f.category == "order" and NOT_AN_EYE_ORDER.search(f"{f.value or ''} {f.text}")):
            B.issue("missing", False, f"Eye not stated for \"{f.text}\".", field="plan_text", facts=[f])


def _review_kind(i: Issue) -> str | None:
    if not i.blocking:
        return "missing" if i.kind == "missing" else None
    return {"contradiction": "contradiction", "laterality": "laterality"}.get(i.kind, "uncertain")


IN_NOTE = lambda f: f.status == "active" and f.source == "physician_statement"


LABEL = re.compile(r"^\s*(?:assessment|impression|plan)\s*:\s*", re.I)


def _text(B, f) -> str:
    """The words for the note or the return visit, without the heading they were dictated under. Order titles keep it: order_issues
    finds an order's sentence by its words, and "plan" is what tells it from an exam sentence about the same test."""
    said = events.display(B, f)
    return LABEL.sub("", said) or said


def _scribe_result(B: Builder, utts):
    transcript = "\n".join(u.text for u, _ in utts)
    exam, evidence = {}, []
    for f in B.facts:
        if f.category == "exam_finding" and IN_NOTE(f) and f.temporality == "current" and (f.eye or f.field == "eom"):
            for t in _exam_targets(f):
                if t in B.blocked or t in refraction.FIELDS.values() or t == "test_results":      # lens powers and results of tests are never taken from a model: scribe.review asks about them
                    continue
                exam[t] = B.combined.get(t, f.value)
                evidence.append(scribe.Evidence(field=t, quote=f.text))
    for fld, typed in B.ctx.physician_entered.items():
        if fld not in EXAM_FIELDS:
            continue
        if fld in exam and _norm(exam[fld]) != _norm(typed):
            B.issue("physician_entered_kept", False, f"{fld}: the conversation suggests \"{exam[fld]}\"; the physician's "
                    f"entry \"{typed}\" is kept.", field=fld)
        exam[fld] = typed
        evidence = [e for e in evidence if e.field != fld]
    assess = [f for f in B.facts if f.category == "assessment" and IN_NOTE(f) and f.temporality == "current"]
    if assess:
        exam["assessment_text"] = "; ".join(dict.fromkeys(_text(B, f) for f in assess))
    plan_cats = ("order", "procedure", "prescription", "follow_up", "patient_instruction")
    plan = [f for f in B.facts if IN_NOTE(f) and not (f.certainty == "negated" and f.category in ("procedure", "order", "prescription"))
            and (f.category in plan_cats or (f.category == "medication" and f.medication
                                                                               and f.medication.action in ("stop", "change")))]
    if plan:
        exam["plan_text"] = "; ".join(dict.fromkeys(_text(B, f) for f in plan))
    for k in ("assessment_text", "plan_text"):
        if k in B.ctx.physician_entered:
            exam[k] = B.ctx.physician_entered[k]
    orders, meds = [], []
    for f in B.facts:
        if not IN_NOTE(f) or f.temporality in ("hypothetical", "historical"):
            continue
        eye = f.eye or "NA"
        if f.category == "order":
            kind = "referral" if f.field == "referral" else "test" if f.field in ("a1c", "blood work", "labs", "carotid") else "imaging"
            orders.append(scribe.Order(kind=kind, title=events.display(B, f), eye=eye))
        elif f.category == "procedure" and f.temporality == "planned" and f.certainty == "asserted":
            orders.append(scribe.Order(kind="procedure", title=events.display(B, f), eye=eye))
        elif f.category == "prescription" and f.certainty != "negated" and f.medication.action in ("start", "continue", "change"):
            meds.append(scribe.MedDraft(name=f.medication.name, eye=eye, sig=f.medication.sig or "not stated"))
    fus = [f for f in B.facts if f.category == "follow_up" and IN_NOTE(f) and f.temporality == "planned"]
    result = scribe.ScribeResult(findings=scribe.Exam(**exam), billing=_billing(B, exam), evidence=evidence,
                                 orders=orders, medications=meds, follow_up=_text(B, fus[-1]) if fus else None)
    return result, transcript


PROC_CODES = {"intravitreal injection": ("67028", "Intravitreal injection"), "YAG capsulotomy": ("66821", "YAG capsulotomy"),
              "selective laser trabeculoplasty": ("65855", "Laser trabeculoplasty"),
              "foreign body removal": ("65222", "Removal of corneal foreign body")}
SIDE = {"OD": "RT", "OS": "LT", "OU": "50"}


def _billing(B: Builder, exam: dict) -> scribe.Billing:
    """Coding SUGGESTION from completed, physician-stated work only; scribe.check() and the biller review it.
    One policy for procedures, imaging and diagnoses (`_eligibility`): any doubt withholds the code and keeps the fact."""
    procs, diags, dx = [], [], []
    for f in B.facts:
        if f.category == "procedure" and f.field in PROC_CODES and f.temporality == "completed":
            if _eligibility(B, f):
                code, desc = PROC_CODES[f.field]
                procs.append(scribe.Code(code=code, description=desc, modifiers=[SIDE[f.eye]]))
        elif f.category == "imaging_interpretation" and f.temporality == "current":
            if not _eligibility(B, f):
                continue
            low = f.text.lower()
            if re.search(r"\boct\b|optical coherence", low):
                nerve = re.search(r"nerve|rnfl|glaucoma", low)
                code = ("92133", "OCT optic nerve") if nerve else ("92134", "OCT retina")
            elif re.search(r"visual field|field test", low):
                code = ("92083", "Visual field examination")
            elif re.search(r"photo", low):
                code = ("92250", "Fundus photography")
            else:
                continue
            if all(d.code != code[0] for d in diags):
                diags.append(scribe.Code(code=code[0], description=code[1], modifiers=[]))
        elif f.category == "assessment" and f.temporality == "current":
            if not _eligibility(B, f):
                continue
            said = f"{f.text} {(f.field or '').replace('age-related macular degeneration', 'amd')}"
            for pat, (codes, desc) in scribe.DX.items():
                if re.search(pat, said, re.I):
                    side = f.eye or "NA"
                    if side in codes and all(d.code != codes[side] for d in dx):
                        dx.append(scribe.Diagnosis(code=codes[side], description=desc, eye=side))
    elements = sum(1 for k in exam if k.rsplit("_", 1)[0] in scribe.EXAM)
    visit = "92014" if elements >= 6 else "92012"
    return scribe.Billing(visit_code=scribe.Code(code=visit, description="Eye exam, established patient (suggestion)", modifiers=[]),
                          procedures=procs, diagnostics=diags, icd10_codes=dx, ncci_flags=[])


def _eligibility(B: Builder, f: Fact) -> bool:
    """THE billing policy. A code is suggested only when ALL of these are supported (a failed one is named in a non-blocking
    "not suggested for billing" issue, and the fact stays where it belongs in the note):
      1 it happened        - the physician stated it as asserted, not negated / uncertain / hypothetical / counterfactual;
      2 this encounter     - the evidence words place it at this visit (not an earlier date, another encounter, a plan);
      3 right provider     - the physician's own statement, not performed by a named other person or elsewhere;
      4 not hearsay        - not what the patient / someone else thinks or says happened;
      5 not reversed       - not later canceled or corrected (the reversal pass marks such facts superseded/contradicted);
      6 laterality         - procedures carry an eye; 7 no unresolved blocking issue is attached to the fact."""
    why = []
    if not IN_NOTE(f):
        return False                              # not an active physician statement: nothing to say about billing
    if f.certainty != "asserted":
        why.append("not stated with certainty")
    if f.category == "procedure" and not f.eye:
        why.append("the eye is not stated")
    u = B.fact_utt.get(f.id)
    i = u.text.find(f.text) if u is not None else -1
    if i < 0:
        why.append("the evidence words could not be re-read")
    elif f.category == "procedure":
        if not S.completion_supported_at(u.text, i, i + len(f.text)):
            ev = S.procedure_event(S.clause_context(u.text, i, i + len(f.text)))
            why.append(ev["note"] if ev and ev["note"] else "the words do not say it was done at this visit")
    elif f.category == "imaging_interpretation":
        ev = S.imaging_event(S.clause_context(u.text, i, i + len(f.text)))
        if not (ev and ev["billable"]):
            why.append(ev["note"] if ev and ev["note"] else "no stated result of a study of this visit")
        if events.disputed(B, f):
            why.append("another statement about this study is in dispute")
    elif f.category == "assessment":
        ctx = S.clause_context(u.text, i, i + len(f.text))
        if S.REPORTED.search(ctx) or S.ELSEWHERE.search(ctx) or S.COUNTERFACTUAL.search(ctx) or S.conditional(ctx):
            why.append("the diagnosis is hearsay, from elsewhere, conditional or counterfactual")
    if any(e.segment_id in B.disputed for e in f.evidence):
        why.append("it rests on a transcript segment that was sent twice with different words")
    if any(x.blocking and f.id in x.fact_ids for x in B.issues):
        why.append("an unresolved review item is attached to it")
    if not why:
        return True
    if not any(f.id in x.fact_ids for x in B.issues):       # say it once, unless a review item already explains it
        B.issue("uncertain", False, f"Not suggested for billing: \"{f.text.strip(' .')}\" ({'; '.join(dict.fromkeys(why))}).",
                field=_scribe_field(f), facts=[f])
    return False


def _sections(B: Builder) -> Sections:
    s = Sections()
    shown = [f for f in B.facts if f.status != "superseded"]
    cc = [f.id for f in shown if f.category == "chief_complaint"]
    if not cc:
        first = next((f for f in shown if f.category == "symptom" and f.certainty != "negated" and f.temporality == "current"
                      and f.source != "physician_statement" and f.field != "vision status"), None)
        cc = [first.id] if first else []
    s.chief_complaint = cc
    for f in shown:
        c = f.category
        if c in REPORTED_ONLY and f.source != "physician_statement":
            s.reported_for_confirmation.append(f.id)        # e.g. the nurse said it: the physician confirms
            continue
        if c == "symptom" and f.field == "vision status":
            s.history_of_present_illness.append(f.id)       # overall course, not a symptom present/absent
        elif c == "symptom":
            if f.temporality == "current" and f.certainty != "negated":
                s.history_of_present_illness.append(f.id)
            (s.pertinent_negatives if f.certainty == "negated" else s.pertinent_positives).append(f.id)
        elif c in ("medical_history", "family_history"):
            s.medical_history.append(f.id)
        elif c == "ocular_history":
            s.ocular_history.append(f.id)
        elif c == "medication":
            s.medications.append(f.id)
            if f.source == "physician_statement" and f.medication and f.medication.action in ("stop", "change"):
                s.plan.append(f.id)
        elif c == "allergy":
            s.allergies.append(f.id)
        elif c == "exam_finding":
            s.examination.append(f.id)
        elif c == "measurement":
            s.measurements.append(f.id)
        elif c == "imaging_interpretation":
            s.imaging_interpretation.append(f.id)
        elif c == "assessment":
            s.assessment.append(f.id)
        elif c in ("order", "procedure", "prescription", "follow_up", "patient_instruction"):
            if f.temporality != "historical":
                s.plan.append(f.id)
            if c == "order" and f.temporality == "planned" or c == "procedure" and f.temporality == "planned":
                s.proposed_orders.append(f.id)
            if c == "prescription" and f.temporality != "hypothetical":
                s.proposed_prescriptions.append(f.id)
            if c == "follow_up":
                s.follow_up.append(f.id)
            if c == "patient_instruction":
                s.patient_instructions.append(f.id)
    return s
