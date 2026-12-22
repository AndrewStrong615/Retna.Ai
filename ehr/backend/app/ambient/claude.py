"""Real provider path: Claude reads de-identified utterances and returns facts in a fixed schema.

Same architecture as the existing scribe (app/scribe.py): Anthropic SDK, structured outputs validated against a
Pydantic model, server-side refusal fallback, typed ScribeError-style failures, never a silent fallback to the
simulated extractor. Differences:
- Off unless BOTH AMBIENT_PROVIDER=anthropic and AMBIENT_ALLOW_PAID_CALLS=1 (no paid call by accident, tests use a
  fake client).
- Input is utterances with their speaker LABELS. The model is told never to infer who spoke; the session derives
  attribution from the labels, not from the model.
- Incremental: only new/changed utterances are sent (up to BATCH per call), each batch with the CONTEXT utterances
  before it as read-only context.
- Every fact must quote the utterance it cites; a quote that is not in those words is dropped and counted
  (`unverified_facts_dropped`), never repaired.
- A quote that exists is not enough: grounding.check() verifies the structured value, eye, structure, negation,
  medication details, time and procedure completion against the quoted clause. Unsupported facts are QUARANTINED
  (kept out of the draft, shown with a blocking review issue), never accepted.
- Focus / eye-correction signals are used only when the utterance itself names that eye.
- Between batches the session may cancel (consent withdrawn, session discarded): no further request is sent.
"""
import os
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from .. import coverage, scribe
from ..scribe_review import sentences
from . import lexicon as L
from .contracts import Category, Certainty, Temporality
from . import grounding
from .extractors import Cancelled, Usage
from .privacy import AmbientError, log
from .rules import Extraction, RawFact, Signals
from .transcript import Utterance

PROMPT_VERSION = "ambient-prompt 2026-12-21.1"
BATCH = int(os.environ.get("AMBIENT_BATCH", "10"))
CONTEXT = 4
MODEL = os.environ.get("AMBIENT_MODEL", scribe.MODEL)
TIMEOUT_S = float(os.environ.get("AMBIENT_TIMEOUT_S", "60"))

STRUCTURES = sorted(L.STRUCT)

PROMPT = f"""You read part of an ophthalmology visit: a conversation between a physician, the patient, and sometimes a
technician, nurse, family member or interpreter. Each utterance is given as  u<N> [<speaker label>]: <words>.
Speaker labels come from the recording system. Never change, guess or infer a speaker. "unknown" stays unknown.

Return the clinically relevant facts stated in the TARGET utterances only (context utterances are for understanding).
Rules:
1. quote: copy the exact words from the cited utterance (a contiguous substring). No quote, no fact.
2. Never add facts that were not said: no normal findings, diagnoses, doses, measurements or decisions by inference.
3. eye: OD = right, OS = left, OU = both. null when the words do not say which eye.
4. certainty: negated for denials/absent findings ("no flashes", "no fluid"); uncertain for hedged words (possibly,
   I think, maybe, likely, can't rule out) or unclear speech; else asserted.
5. temporality: historical (past events, prior visits, "last year"), current (today's findings/complaints),
   planned (decided future action), hypothetical (conditional or "we might"), completed (a procedure done at THIS
   visit). A procedure is completed only when the words say it was done at this visit; "almost", "was going to",
   declined, canceled, scheduled, recommended, done last week / in 2022 / by another doctor or clinic are NOT completed
   (historical for past procedures). "today" elsewhere in the sentence does not make an earlier event current.
6. Exam findings (category exam_finding) only from physician statements about today's exam (a nurse's or technician's
   description is still reported with its own speaker label; the system keeps it out of the note); structure must be one of
   {", ".join(STRUCTURES)}. Measurements: measure iop, va_cc, va_sc or va (type not said); value as spoken in digits.
7. relayed=true when the speaker repeats what someone else reported ("you said your right eye is blurry").
8. Medications: med_name, med_action (start, continue, stop, change, reported_use, adherence_issue), med_sig only as spoken.
   Category prescription = the physician's instruction at this visit (start, continue, change); category medication = what
   the patient takes, and any stop. Anti-VEGF drugs given as injections are procedures, not prescriptions.
9. Questions are not facts. If the physician asks about symptoms, list them in signals.question_symptoms; a bare
   yes/no answer gets signals.answer.
10. signals.focus_eye: the physician announces which eye they are examining ("now the left eye").
    signals.eye_correction: the physician says the previous statement was about the other eye.
    signals.corrects_previous: the utterance corrects what the same speaker said just before.
11. Ignore small talk and anything not clinical. Return empty lists when nothing qualifies."""


class PFact(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ref: str
    quote: str
    category: Category
    structure: str | None
    measure: Literal["iop", "va_cc", "va_sc", "va"] | None
    value: str | None
    eye: Literal["OD", "OS", "OU"] | None
    certainty: Certainty
    temporality: Temporality
    relayed: bool
    med_name: str | None
    med_action: Literal["start", "continue", "stop", "change", "reported_use", "adherence_issue"] | None
    med_sig: str | None


class PSignal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ref: str
    focus_eye: Literal["OD", "OS", "OU"] | None
    eye_correction: Literal["OD", "OS", "OU"] | None
    corrects_previous: bool
    question_symptoms: list[str]
    answer: Literal["yes", "no"] | None


class PBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    facts: list[PFact]
    signals: list[PSignal]


def render(batch: list[Utterance], context: list[Utterance]) -> str:
    lines = ["CONTEXT (do not extract):"] + [f"u{u.index} [{u.speaker}]: {u.text}" for u in context]
    lines += ["", "TARGET:"] + [f"u{u.index} [{u.speaker}]{' (unfinished)' if u.incomplete else ''}: {u.text}" for u in batch]
    return "\n".join(lines)


KEEP = re.compile(r"\bkeep\b", re.I)
_USES_NOW = re.compile(r"\byou(?:'re|'ve| are| have)?\s+(?:still |been |already )*(?:on|use|using|take|taking)\b", re.I)


def _around(text: str, quote: str) -> str:
    """The sentence(s) of the utterance that hold the quote."""
    at = text.lower().find(quote.strip().lower())
    return " ".join(text[s:e] for s, e in sentences(text) if s < at + len(quote.strip()) and at < e) if at >= 0 else quote


def _as_instruction(u: Utterance, p: "PFact") -> "PFact":
    """A provider may label "come back in 4 weeks" as current, or "start timolol twice a day" as a medication the patient is on.
    The draft files only a planned follow-up and only category prescription, so those labels used to lose the return visit and
    the prescription without a word. Same words, same facts; only the label is brought to the one the draft files under, and only
    when the whole sentence (not just the quoted part) is an instruction: "do not start ..." and "did he start ...?" are left alone."""
    if not coverage.instructs(_around(u.text, p.quote), p.quote):
        return p
    if p.category == "follow_up" and p.temporality == "current":
        return p.model_copy(update={"temporality": "planned"})
    if p.category == "medication" and u.speaker == "physician" and not p.relayed and p.certainty == "asserted" \
            and p.med_action in ("start", "continue", "change") and p.temporality in ("current", "planned") \
            and (L.START_MED.search(p.quote) or L.CONTINUE_MED.search(p.quote) or L.CHANGE_MED.search(p.quote) or KEEP.search(p.quote)) \
            and not _USES_NOW.search(p.quote) and not p.quote.rstrip().endswith("?"):
        return p.model_copy(update={"category": "prescription"})
    return p


def to_extraction(u: Utterance, facts: list[PFact], signals: list[PSignal], usage: Usage) -> Extraction:
    out, sig, held = [], Signals(), []
    low = u.text.lower()
    for p in facts:
        p = _as_instruction(u, p)
        q = p.quote.strip()
        i = low.find(q.lower()) if q else -1
        if i < 0:
            usage.dropped += 1
            continue
        if p.category == "exam_finding" and p.structure not in L.STRUCT:
            usage.dropped += 1
            continue
        a, b = i, i + len(q)
        adj, reasons = grounding.check(u.text, a, b, p)
        if reasons:
            usage.quarantined += 1
            held.append({"category": p.category, "field": p.structure or p.measure or p.med_name, "value": p.value or p.med_name,
                         "eye": p.eye, "certainty": p.certainty, "temporality": p.temporality, "reasons": reasons, "a": a, "b": b})
            continue
        eye = p.eye
        notes = []
        if "eye" in adj:
            eye = adj["eye"]
            usage.eye_removed += 1
            notes.append(adj["note"])
        if "span" in adj:
            a, b = adj["span"]
        field = p.structure if p.category == "exam_finding" else adj.get("procedure")
        if p.category == "measurement" and p.measure:
            field = p.measure + (f"_{eye.lower()}" if eye in ("OD", "OS") else "")
        med = {"name": p.med_name, "action": p.med_action, "sig": p.med_sig} if p.med_name and p.med_action else None
        if p.category in ("medication", "prescription") and med is None:
            usage.dropped += 1
            continue
        out.append(RawFact(p.category, a, b, u.text[a:b], field=field or (p.med_name if med else None),
                           value=p.value, eye=eye, certainty=p.certainty, temporality=p.temporality, med=med,
                           reported=p.relayed, notes=notes))
    for s in signals:
        if s.focus_eye and grounding.signal_eye_ok(u.text, s.focus_eye):
            sig.focus_eye = sig.focus_eye or s.focus_eye
            sig.focus_span = (0, len(u.text))
        if s.eye_correction and grounding.signal_eye_ok(u.text, s.eye_correction):
            sig.eye_correction = sig.eye_correction or s.eye_correction
        sig.corrects_previous |= s.corrects_previous
        asked = [t for t in s.question_symptoms if grounding.value_supported(t, u.text)[0]]
        if asked:                                  # only symptoms actually named in the question
            sig.question_terms += asked
            sig.question_span = (0, len(u.text))
        if s.answer == "no" and L.ANSWER_NO.match(u.text.strip()) or s.answer == "yes" and L.ANSWER_YES.match(u.text.strip()):
            sig.answer = sig.answer or s.answer
    return Extraction(out, sig, held)


class ClaudeExtractor:
    name = "anthropic"
    simulated = False
    needs_deid = True
    version = "ambient-claude 1.0"
    prompt_version = PROMPT_VERSION

    def __init__(self, client=None, model: str | None = None):
        self.model = model or MODEL
        self._client = client
        if client is None and os.environ.get("AMBIENT_ALLOW_PAID_CALLS") != "1":
            raise AmbientError("not_authorized", "paid AI calls are off: set AMBIENT_ALLOW_PAID_CALLS=1 to allow them")

    def client(self):
        if self._client is None:
            import anthropic
            self._client = anthropic.Anthropic(timeout=TIMEOUT_S, max_retries=2)
        return self._client

    def extract_many(self, todo: list[Utterance], all_utts: list[Utterance], usage: Usage, should_stop=None) -> dict[str, Extraction]:
        out: dict[str, Extraction] = {}
        todo = sorted(todo, key=lambda u: u.index)
        for i in range(0, len(todo), BATCH):
            if should_stop is not None and should_stop():
                raise Cancelled()          # consent withdrawn / session discarded: no further request
            batch = todo[i:i + BATCH]
            first = batch[0].index
            context = all_utts[max(0, first - CONTEXT):first]
            parsed = self._call(render(batch, context), usage)
            by_ref = {f"u{u.index}": u for u in batch}
            for u in batch:
                ref = f"u{u.index}"
                out[u.key] = to_extraction(u, [f for f in parsed.facts if f.ref == ref],
                                           [s for s in parsed.signals if s.ref == ref], usage)
            usage.dropped += sum(1 for f in parsed.facts if f.ref not in by_ref)
        return out

    def _call(self, text: str, usage: Usage) -> PBatch:
        import anthropic
        try:
            r = self.client().beta.messages.parse(
                model=self.model, max_tokens=16000, system=PROMPT,
                betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                output_format=PBatch, messages=[{"role": "user", "content": text}])
        except anthropic.RateLimitError:
            raise AmbientError("rate_limited", "AI service busy (429) after retries", True) from None
        except anthropic.APITimeoutError:
            raise AmbientError("timeout", f"AI service did not answer within {TIMEOUT_S:.0f} s", True) from None
        except anthropic.APIConnectionError:
            raise AmbientError("unavailable", "AI service unreachable (network)", True) from None
        except anthropic.AuthenticationError:
            raise AmbientError("unavailable", "AI service rejected the credentials", False) from None
        except anthropic.APIStatusError as exc:
            raise AmbientError("unavailable", f"AI service error {exc.status_code}", exc.status_code >= 500) from None
        except ValidationError as exc:
            raise AmbientError("invalid_output", f"AI reply failed schema validation ({exc.error_count()} errors)", True) from None
        usage.calls += 1
        u = getattr(r, "usage", None)
        usage.input_tokens += getattr(u, "input_tokens", 0) or 0
        usage.output_tokens += getattr(u, "output_tokens", 0) or 0
        if r.stop_reason == "refusal":
            raise AmbientError("refused", "AI service declined this conversation", False)
        if r.parsed_output is None:
            raise AmbientError("invalid_output", f"AI reply had no structured result (stop_reason={r.stop_reason})", True)
        log("provider_call", chars=len(text), input_tokens=usage.input_tokens, output_tokens=usage.output_tokens)
        return r.parsed_output
