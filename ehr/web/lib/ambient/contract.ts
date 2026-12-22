// TypeScript mirror of the backend's versioned ambient contracts: the EHR API ambient-ehr/1.0
// (ehr/backend/docs/AMBIENT_EHR_API.md, PR 84) and the engine draft inside it (app/ambient/CONTRACT.md, output-1.2.json).
// Both are owned by the backend. Only the fields this screen reads are typed; the server refuses unknown INPUT fields, so every
// field we SEND is exactly the contract's. If the backend bumps the contract, AMBIENT_CONTRACT must change with it and the
// client refuses a draft of another major version (see adapter.ts `checkDraft`).
import type { Note } from "@/lib/encounter/model";

export const API_VERSION = "1.0";          // ambient-ehr/1.0, routes under /ambient/v1
export const AMBIENT_CONTRACT = "1.2";     // the engine draft inside responses (AmbientDraft 1.2)
export const INPUT_VERSION = "1.2";

export type Speaker = "physician" | "patient" | "technician" | "nurse" | "family" | "interpreter" | "other" | "unknown";
export type Eye = "OD" | "OS" | "OU";

// Input: one transcriber segment. The same id sent again = a retry (identical) or a revision (higher `revision`).
export type Segment = { id: string; speaker: Speaker; text: string; start_ms: number | null; end_ms: number | null; final: boolean; revision: number; seq: number; confidence?: number | null };

// Session (ambient-ehr/1.0, ehr/backend/docs/AMBIENT_EHR_API.md "Session"). No transcript words are ever in it.
export type SessionState = "recording" | "paused" | "stopped" | "discarded" | "withdrawn" | "closed";
export type ConsentBy = "patient" | "guardian" | "representative";
export type ConsentMethod = "verbal" | "written" | "electronic";
export type Session = {
  api_version?: string; session_id: string; encounter_id: string; state: SessionState; recording: boolean; consented: boolean;
  consent: { given_by: ConsentBy; method: ConsentMethod; recorded_by?: string; recorded_at?: string } | null;
  segments: number; transcript_revision: number; rejected_segments: number; row_version: number;
  identity: { version: number; signing_blocked: boolean; holds: { hold_id: string; status: string }[] };
  finalized: { draft_version: number; transcript_revision: number; identity_version: number; created_at: string }[];
  provider: string; simulated: boolean; created_at?: string; updated_at?: string; expires_at?: string | null; end_reason?: string | null; replayed?: boolean;
};
export type Capabilities = { api_version: string; enabled: boolean; provider: string; simulated: boolean; draft_schema: string; segment_schema_versions: string[]; max_segments_per_request: number; retention_hours: number };

// Output
export type EvidenceRef = { segment_id: string; quote: string; speaker: Speaker; start_ms: number | null; end_ms: number | null };
export type Source = "physician_statement" | "patient_reported" | "technician_reported" | "nurse_reported" | "family_reported" | "interpreter_reported" | "other_reported" | "unattributed";
export type Fact = {
  id: string; category: string; field: string | null; text: string; value: string | null; eye: Eye | null; source: Source; attribution_reliable: boolean;
  certainty: "asserted" | "negated" | "uncertain"; temporality: "current" | "historical" | "planned" | "hypothetical" | "completed";
  status: "active" | "superseded" | "contradicted"; superseded_by: string | null; evidence: EvidenceRef[]; notes?: string[];
  medication?: { name: string; action: string; sig: string | null } | null;
};
export type IssueKind = "uncertain" | "contradiction" | "missing" | "attribution" | "laterality" | "incomplete" | "low_confidence" | "physician_entered_kept" | "unsupported_fact" | "transcript_revision";
export type Issue = { id: string; kind: IssueKind; blocking: boolean; field: string | null; fact_ids: string[]; message: string; evidence?: EvidenceRef[] };
export const SECTIONS = ["chief_complaint", "history_of_present_illness", "medical_history", "ocular_history", "pertinent_positives", "pertinent_negatives", "medications", "allergies",
  "examination", "measurements", "imaging_interpretation", "assessment", "plan", "proposed_orders", "proposed_prescriptions", "follow_up", "patient_instructions", "reported_for_confirmation"] as const;
export type SectionName = (typeof SECTIONS)[number];
export type Sections = Partial<Record<SectionName, string[]>>;
export type IdentityHold = {
  id: string; status: "open" | "resolved" | "wrong_patient_confirmed"; warning_quote: string; spoken_evidence: string[]; fact_ids: string[];
  required_action: "resolve_identity"; explanation: string; resolution: string | null; resolved_by: string | null; resolved_at: string | null; warning_in_transcript?: boolean;
};
export type IdentityState = { version: number; holds: IdentityHold[]; signing_blocked: boolean };
export type Processing = { provider: string; simulated: boolean; model: string; transcript_revision: number; transcript_digest: string; segments_received: number; elapsed_ms: number };
export type AmbientDraft = {
  schema_version: string; encounter_id: string; draft_only: true; scribe_result: Note; problems: string[]; facts: Fact[]; sections: Sections;
  uncertainties: Issue[]; contradictions: Issue[]; omissions: Issue[]; attribution: Issue[]; physician_entered_kept: Issue[];
  quarantined_facts?: { id: string; category: string; field: string | null; reasons: string[]; evidence: EvidenceRef[] }[];
  identity: IdentityState; processing: Processing;
};

// The physician's explicit resolution of a wrong-patient hold. The server builds the actor from the signed-in provider and
// the patient from the encounter: the browser never sends either.
export type IdentityAction = "confirm_right_patient" | "confirm_wrong_patient";
export type IdentityResolutionRequest = { request_id: string; hold_id: string; action: IdentityAction; attest: true; reason?: string; expected_identity_version: number };
export type IdentityResolutionResult = { result: "released" | "confirmed_wrong" | "already_resolved"; hold_id: string; session: Session };
export type FinalizeRequest = { request_id: string; expected_draft_version: number; expected_working_revision: number | null };

// Error codes: the server's `detail.code` (AMBIENT_EHR_API.md "Errors") or the client's own.
export type AmbientErrorKind = "unavailable" | "network" | "signed_out" | "server" | "invalid" | "not_encounter_provider" | "encounter_not_found" | "session_not_found"
  | "encounter_signed" | "active_session_exists" | "request_id_reused" | "consent" | "session_expired" | "session_changed" | "draft_version_changed"
  | "working_draft_exists" | "identity_conflict" | "identity_refused" | "nothing_to_finalize" | "mic_denied" | "mic_missing" | "transcriber";
export class AmbientError extends Error {
  constructor(public kind: AmbientErrorKind | string, message: string, public retryable = false, public status?: number, public extra: Record<string, any> = {}) { super(message); }
}

// Every issue list of a draft, in the order the physician should see them (most dangerous kinds first).
const KIND_RANK: Record<string, number> = { contradiction: 0, laterality: 1, physician_entered_kept: 2, unsupported_fact: 3, transcript_revision: 4, uncertain: 5, attribution: 6, missing: 7, incomplete: 8, low_confidence: 9 };
export function issuesOf(d: AmbientDraft | null): Issue[] {
  if (!d) return [];
  const all = [...d.contradictions, ...d.uncertainties, ...d.omissions, ...d.attribution, ...d.physician_entered_kept];
  const seen = new Set<string>();
  return all.filter((i) => (seen.has(i.id) ? false : (seen.add(i.id), true)))
    .sort((a, b) => Number(b.blocking) - Number(a.blocking) || (KIND_RANK[a.kind] ?? 9) - (KIND_RANK[b.kind] ?? 9));
}

// Rendered, speaker-labelled transcript (what the note stores as its dictation, INTEGRATION.md 2). Final segments only, in order.
const WHO: Record<Speaker, string> = { physician: "Physician", patient: "Patient", technician: "Technician", nurse: "Nurse", family: "Family", interpreter: "Interpreter", other: "Other", unknown: "Speaker" };
export const speakerWord = (s: Speaker) => WHO[s] ?? "Speaker";
export function renderTranscript(segs: Segment[]): string {
  return [...segs].filter((s) => s.final && s.text.trim()).sort((a, b) => (a.start_ms ?? 0) - (b.start_ms ?? 0) || a.seq - b.seq)
    .map((s) => `${speakerWord(s.speaker)}: ${s.text.trim()}`).join("\n");
}
// Only what the PHYSICIAN said, one final segment per line (the test mock's stand-in for finalize sends this to /process).
export const physicianText = (segs: Segment[]) => [...segs].filter((s) => s.final && s.speaker === "physician" && s.text.trim())
  .sort((a, b) => (a.start_ms ?? 0) - (b.start_ms ?? 0) || a.seq - b.seq).map((s) => s.text.trim()).join("\n");
