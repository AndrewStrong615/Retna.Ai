// Optional save/resume for the SYNTHETIC draft. Namespaced, versioned and scoped by patient + encounter, so one
// patient's draft can never load into another's. Nothing here is a real chart; "Reset" removes it.
import { TODAY } from "./fixtures";
import type { PatientKey, State } from "./types";

const VERSION = 1;
export const storageKey = (patient: PatientKey) => `aetheris-encounter-preview:v${VERSION}:${patient}:${patient}-${TODAY}`;

type Saved = Pick<State, "phase" | "wall" | "elapsed" | "segs" | "editedTranscript" | "draft" | "serverRevision" | "manual" | "tab">;

export function saveDraft(s: State): void {
  try {
    const saved: Saved = { phase: s.phase, wall: s.wall, elapsed: s.elapsed, segs: s.segs, editedTranscript: s.editedTranscript, draft: s.draft, serverRevision: s.serverRevision, manual: s.manual, tab: s.tab };
    localStorage.setItem(storageKey(s.patient), JSON.stringify({ version: VERSION, patient: s.patient, saved }));
  } catch { /* private mode or storage full: the preview then keeps drafts in memory only */ }
}

export function loadDraft(patient: PatientKey): Partial<State> | null {
  try {
    const raw = localStorage.getItem(storageKey(patient));
    if (!raw) return null;
    const j = JSON.parse(raw);
    if (j.version !== VERSION || j.patient !== patient || !j.saved) return null; // wrong version or wrong patient: ignore
    const sv = j.saved as Saved;
    // A saved mid-dictation state resumes as paused: nothing keeps recording behind the physician's back.
    return { ...sv, phase: sv.phase === "dictating" ? "paused" : sv.phase === "finalizing" ? "paused" : sv.phase };
  } catch { return null; }
}

export function clearDraft(patient: PatientKey): void {
  try { localStorage.removeItem(storageKey(patient)); } catch { /* ignore */ }
}
