"""Versioned JSON contracts of the ambient service (input 1.0/1.1, output 1.1).

1.1 is additive (backward compatible): input segments may carry `revision`; output adds `quarantined_facts`,
issue kinds `unsupported_fact` / `transcript_revision`, ignored reason `conflict`, and Processing counters.
A 1.0 input is accepted unchanged.

The authoritative description is CONTRACT.md in this folder; schema/*.json are generated from these models
(`python -m app.ambient schema`). Rules:
- Input is an ordered (or not) stream of transcript segments. Nothing else is required.
- There is no audio field on purpose: raw recordings never enter this service.
- Segment text is clinical content. Its repr() is redacted so it cannot reach a log line by accident.
- Output is a DRAFT. It carries no action: nothing in it signs, bills, orders or prescribes.
"""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .. import scribe

INPUT_SCHEMA_VERSIONS = ("1.0", "1.1", "1.2")
INPUT_SCHEMA_VERSION = "1.2"
OUTPUT_SCHEMA_VERSION = "1.2"

Speaker = Literal["physician", "patient", "technician", "nurse", "family", "interpreter", "other", "unknown"]   # nurse: 1.2
Eye = Literal["OD", "OS", "OU"]


class Segment(BaseModel):
    """One piece of transcript as the speech engine produced it."""
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=128, description="stable id; the same id sent again replaces the earlier text")
    speaker: Speaker = Field("unknown", description="who spoke, as labelled upstream; 'unknown' when not reliable")
    text: str = Field(max_length=5000)
    start_ms: int | None = Field(None, ge=0)
    end_ms: int | None = Field(None, ge=0)
    final: bool = Field(True, description="false = provisional (still being recognised); never used for the draft")
    corrects: str | None = Field(None, max_length=128, description="id of an earlier segment this one replaces")
    confidence: float | None = Field(None, ge=0, le=1, description="speech-recognition confidence, if the engine gives one")
    seq: int | None = Field(None, description="sender's order number, used when timestamps are missing")
    revision: int | None = Field(None, ge=0, description="(1.1) version of THIS segment's text, increasing with each "
                                 "re-recognition; a lower or equal revision never replaces a higher one")

    def __repr__(self) -> str:   # never print the words
        return f"Segment(id={self.id!r}, speaker={self.speaker}, chars={len(self.text)}, final={self.final})"

    __str__ = __repr__


class EncounterContext(BaseModel):
    """Optional facts the EHR already holds. Used to compare, never overwritten by the ambient draft."""
    model_config = ConfigDict(extra="forbid")
    baseline: dict[str, float | str] = Field(default_factory=dict,
                                             description="technician values on file, e.g. iop_od, va_cc_os, chief_complaint")
    physician_entered: dict[str, str] = Field(default_factory=dict,
                                              description="Exam fields the physician typed; kept as typed")
    date_of_service: str | None = Field(None, description="ISO date, for the coding rules in force")
    deid: dict[str, str] = Field(default_factory=dict,
                                 description="first_name / last_name / dob (ISO) to mask before any provider call")
    patient_id: str | None = Field(None, max_length=128, description="opaque id of the patient this encounter belongs to. An identity "
                                   "resolution must name it; a session without one cannot be resolved (fail closed).")


class TranscriptInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["1.0", "1.1", "1.2"]
    encounter_id: str = Field(min_length=1, max_length=128)
    segments: list[Segment] = Field(default_factory=list, max_length=5000)
    context: EncounterContext = Field(default_factory=EncounterContext)


# ------------------------------------------------------------------ output

Category = Literal["chief_complaint", "symptom", "medical_history", "family_history", "ocular_history", "medication",
                   "allergy", "exam_finding", "measurement", "imaging_interpretation", "assessment", "order",
                   "prescription", "procedure", "follow_up", "patient_instruction"]
Source = Literal["physician_statement", "patient_reported", "technician_reported", "nurse_reported", "family_reported",
                 "interpreter_reported", "other_reported", "unattributed"]
Certainty = Literal["asserted", "negated", "uncertain"]
Temporality = Literal["current", "historical", "planned", "hypothetical", "completed"]


class EvidenceRef(BaseModel):
    segment_id: str
    quote: str = Field(description="exact words of that segment (de-identified when a provider produced the fact)")
    speaker: Speaker
    start_ms: int | None = None
    end_ms: int | None = None


class MedicationDetail(BaseModel):
    name: str
    action: Literal["start", "continue", "stop", "change", "reported_use", "adherence_issue"]
    sig: str | None = Field(None, description="frequency/dose words exactly as spoken; null when not said")


class Fact(BaseModel):
    id: str
    category: Category
    field: str | None = Field(None, description="Exam field (e.g. macula_od) or measurement (iop_od, va_cc_os)")
    text: str = Field(description="the statement, in the speaker's words")
    value: str | None = None
    eye: Eye | None = None
    source: Source
    attribution_reliable: bool
    certainty: Certainty
    temporality: Temporality
    status: Literal["active", "superseded", "contradicted"] = "active"
    superseded_by: str | None = None
    medication: MedicationDetail | None = None
    evidence: list[EvidenceRef]
    notes: list[str] = []


class Issue(BaseModel):
    id: str
    kind: Literal["uncertain", "contradiction", "missing", "attribution", "laterality", "incomplete",
                  "low_confidence", "physician_entered_kept", "unsupported_fact", "transcript_revision"]
    blocking: bool
    field: str | None = None
    fact_ids: list[str] = []
    message: str
    evidence: list[EvidenceRef] = []


class Sections(BaseModel):
    """Fact ids per note section, in time order."""
    chief_complaint: list[str] = []
    history_of_present_illness: list[str] = []
    medical_history: list[str] = []
    ocular_history: list[str] = []
    pertinent_positives: list[str] = []
    pertinent_negatives: list[str] = []
    medications: list[str] = []
    allergies: list[str] = []
    examination: list[str] = []
    measurements: list[str] = []
    imaging_interpretation: list[str] = []
    assessment: list[str] = []
    plan: list[str] = []
    proposed_orders: list[str] = []
    proposed_prescriptions: list[str] = []
    follow_up: list[str] = []
    patient_instructions: list[str] = []
    # (1.2) clinical statements by someone other than the physician (nurse, technician, family...): exam findings,
    # assessments, orders, procedures, prescriptions. Shown for the physician to confirm; never in the sections above
    reported_for_confirmation: list[str] = []


class Ignored(BaseModel):
    segment_id: str
    reason: Literal["duplicate", "provisional", "replaced", "no_clinical_content", "stale", "conflict"]


class QuarantinedFact(BaseModel):
    """(1.1) A provider fact whose structured value is NOT supported by its own quoted words. Never used in the draft;
    shown so the physician can see what the model claimed and why it was held back."""
    id: str
    category: str
    field: str | None = None
    value: str | None = None
    eye: Eye | None = None
    certainty: str | None = None
    temporality: str | None = None
    reasons: list[str]
    evidence: list[EvidenceRef]


class Processing(BaseModel):
    provider: str
    simulated: bool
    model: str
    extractor_version: str
    prompt_version: str | None = None
    transcript_revision: int
    transcript_digest: str
    segments_received: int
    utterances: int
    utterances_extracted: int
    cache_hits: int
    provider_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    unverified_facts_dropped: int = 0
    facts_quarantined: int = 0
    eye_labels_removed: int = 0
    regenerations: int = Field(0, description="times the draft was rebuilt because the transcript changed during processing")
    elapsed_ms: float


# ------------------------------------------------------------------ identity (wrong-patient) holds

class Actor(BaseModel):
    """WHO is acting, as established by the caller's authentication (this service has no login of its own and is not mounted).
    A future router builds it only from a verified session, never from anything in a transcript."""
    model_config = ConfigDict(extra="forbid")
    user_id: str = Field(min_length=1, max_length=128)
    role: Literal["physician", "nurse", "technician", "front_desk", "biller", "admin", "unknown"]
    auth_session_id: str = Field(min_length=1, max_length=128, description="id of the authenticated session the action came from")


class IdentityResolution(BaseModel):
    """The ONLY way to release a wrong-patient hold: an explicit physician action bound to this encounter, this patient and this
    hold. Spoken statements are evidence for the physician and never release it."""
    model_config = ConfigDict(extra="forbid")
    hold_id: str = Field(min_length=1, max_length=64)
    action: Literal["confirm_right_patient", "confirm_wrong_patient"]
    encounter_id: str = Field(min_length=1, max_length=128)
    patient_id: str = Field(min_length=1, max_length=128)
    resolved_by: Actor
    request_id: str = Field(min_length=1, max_length=128, description="idempotency key: a replay changes nothing")
    attest: Literal[True] = Field(description="the physician attests they checked the patient's identity against the chart")
    reason: str | None = Field(None, max_length=500)
    expected_version: int | None = Field(None, ge=0, description="the identity version of the draft the physician looked at; a "
                                         "decision made since then refuses this action (conflict, retry after re-reading the draft)")


class IdentityHold(BaseModel):
    id: str
    status: Literal["open", "resolved", "wrong_patient_confirmed"]
    warning_quote: str = Field(description="the words that opened it")
    spoken_evidence: list[str] = Field(default_factory=list, description="later spoken statements about identity: evidence only")
    fact_ids: list[str] = []
    required_action: Literal["resolve_identity"] = "resolve_identity"
    explanation: str
    resolution: str | None = None
    resolved_by: str | None = None
    resolved_at: str | None = None
    warning_in_transcript: bool = Field(True, description="false: the words that opened this hold were revised or removed since; "
                                        "the hold is kept anyway (it is stored apart from the transcript) and covers the whole visit")


class IdentityState(BaseModel):
    version: int = Field(0, description="counts every identity decision and every newly registered warning of the session: an "
                         "action or a draft made against an older version is refused or regenerated")
    holds: list[IdentityHold] = []
    signing_blocked: bool = Field(False, description="true while any hold is open or confirmed wrong: nothing here may be signed")


class AmbientDraft(BaseModel):
    schema_version: Literal["1.2"] = "1.2"
    encounter_id: str
    draft_only: Literal[True] = True
    scribe_result: scribe.ScribeResult = Field(description="compatible with the existing /process draft")
    problems: list[str] = Field(default_factory=list, description="scribe.check() billing problems")
    facts: list[Fact]
    sections: Sections
    uncertainties: list[Issue]
    contradictions: list[Issue]
    omissions: list[Issue]
    attribution: list[Issue]
    physician_entered_kept: list[Issue]
    ignored_segments: list[Ignored]
    quarantined_facts: list[QuarantinedFact] = Field(default_factory=list)
    identity: IdentityState = Field(default_factory=IdentityState, description="additive in 1.2: wrong-patient holds and their resolution")
    processing: Processing
