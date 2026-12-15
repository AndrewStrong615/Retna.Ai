// Typed view models for the encounter preview. Everything here is SYNTHETIC. These shapes are what a future
// integration would map the real encounter API onto (see INTEGRATION.md in the parent folder).

export type Eye = "OD" | "OS";
export type PatientKey = "mitchell" | "okafor";

/** Where a value came from. Drives the visible source tag on every note field. */
export type Source = "dictation" | "technician" | "previous" | "assistant" | "physician";

export interface PatientProfile {
  key: PatientKey;
  name: string;
  initials: string;
  age: number;
  sex: string;
  dob: string;
  mrn: string;
  reason: string;
  room: string;
  appointment: string;
  allergies: { substance: string; reaction: string }[] | "none-confirmed" | "unknown";
  problems: { text: string; eye?: Eye | "OU"; since: string }[];
  medications: { name: string; eye?: Eye | "OU"; sig: string; source: string }[];
  lastVisit: { date: string; by: string; summary: string; iop: { od: number; os: number }; va: { od: string; os: string }; exam: Record<string, string> };
  previousNote: string;
  notOnFile: string[];
  confirmedAbsent: string[];
}

export interface Measurements {
  va: { od: string; os: string };
  iop: { od: number; os: number };
  pupils: string;
  dilation: string;
  intake: "complete";
  by: string;
  at: string;
}

export interface IopPoint { date: string; od: number; os: number }

export interface Segment {
  id: number;
  text: string;
  provisional: string;
  startAt: number; // speech seconds at which it first appears (provisional)
  latency: number; // simulated seconds until the final text arrives
}

export interface DraftFieldSpec {
  value: string | null;
  source: Source;
  evidence: number[]; // segment ids the value came from
}

export interface ReviewSpec {
  id: string;
  field: string;
  message: string;
  why: string; // why the server flagged it, in plain words
  choices: { label: string; value: string | null }[]; // the real decisions offered
}

export interface DraftSpec {
  fields: Record<string, DraftFieldSpec>;
  review: ReviewSpec[];
}

export interface ImagingStudy {
  id: string;
  eye: Eye;
  date: string | null;
  label: string;
  cup: number; // illustrative cup-to-disc drawing size only; NOT a measurement
}

export interface PatientFixture {
  profile: PatientProfile;
  measurements: Measurements;
  trend: IopPoint[]; // includes today's point (equals the measurement strip)
  script: Segment[];
  draft: DraftSpec;
  studies: ImagingStudy[];
}

export interface Field {
  key: string;
  value: string | null;
  source: Source;
  originalValue: string | null;
  originalSource: Source;
  evidence: number[];
}

export interface Resolution { kind: "confirm" | "correct" | "remove"; value: string | null }

export interface ReviewItem extends ReviewSpec { resolution: Resolution | null }

export interface HistoryEntry { field: string; from: string | null; to: string | null; by: "physician" | "review"; kind: string }

export interface Draft {
  revision: number;
  fields: Record<string, Field>;
  review: ReviewItem[];
  history: HistoryEntry[];
  valid: boolean; // false once the transcript changed after generation
  reconciled: boolean; // physician explicitly accepted the draft against a changed transcript
  keptEdits: number; // physician edits carried over on regeneration
}

export interface SegState { id: number; state: "provisional" | "final"; appearedWall: number }

export interface Scenarios {
  missingIntake: boolean;
  genFailure: boolean; // next draft generation fails once
  staleRevision: boolean; // the server's draft moved on after generation
  noPriorImaging: boolean;
  saveFailure: boolean; // next save fails once
  signRejection: boolean; // next signature is rejected once
  longText: boolean;
}

export type Phase = "start" | "dictating" | "paused" | "finalizing" | "drafted" | "signed";
export type Dialog = null | "chart" | "imaging" | "sign" | "context" | "side" | "demo" | "history";
export type Tab = "draft" | "transcript" | "previous";

/** Why this window's copy can no longer be written: another window signed, saved a newer version, or reset the encounter. */
export type ConflictKind = "signed" | "updated" | "reset";
/** Storage identity of this window's copy. `encounterId` = which encounter (new on every reset), `rev` = how many successful
 *  writes it had when this window last read or wrote it (the compare-and-set token). Not the clinical draft revision. */
export interface Sync { encounterId: string; rev: number; conflict: ConflictKind | null }
export interface Rescued { field: string; value: string | null }

export interface SaveState { status: "saved" | "dirty" | "saving" | "failed"; at: string | null; error?: string; reqId: number }
export interface SignState { status: "idle" | "submitting" | "rejected" | "stale" | "storage" | "signed"; error?: string; reqId: number }
export interface GenState { status: "idle" | "running" | "failed"; reqId: number; error?: string; kind?: "failed" | "unsupported" }

export interface ImagingView {
  eye: Eye;
  priorId: string | null;
  mode?: "side" | "blink"; // side by side (default) or one image at a time
  blinkShowPrior?: boolean;
  crossEye: boolean; // intentional comparison of OD against OS
  otherEyeStudy: string | null;
}

export interface State {
  epoch: number; // bumps on patient switch or reset: late async results with an old epoch are ignored
  patient: PatientKey;
  scenarios: Scenarios;
  phase: Phase;
  wall: number;
  elapsed: number;
  segs: SegState[];
  editedTranscript: string | null; // physician-edited transcript text (null = as dictated)
  gen: GenState;
  draft: Draft | null;
  serverRevision: number;
  manual: { iopOd: string; iopOs: string; notObtained: boolean };
  save: SaveState;
  sign: SignState;
  tab: Tab;
  selected: string | null; // field whose source evidence is shown
  dialog: Dialog;
  imaging: ImagingView;
  sync: Sync;
  rescued: Rescued[] | null; // this window's unsaved physician entries that were NOT applied when the latest version was loaded
  notice: string | null; // honest message about storage or a saved record (never shown as success)
  exitAfterSave: boolean;
  exited: boolean; // Save & exit pressed and the save succeeded
  counts: { clicks: number; keys: number; nav: number; decisions: number };
  clock: number; // monotonically increasing id source for request ids
}
