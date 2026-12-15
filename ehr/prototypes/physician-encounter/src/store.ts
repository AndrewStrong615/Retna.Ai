// Save/resume for the SYNTHETIC encounter, kept in this browser only. Scoped by patient + encounter, versioned, and
// validated on load. It stores EVERYTHING that decides what the screen shows: phase (including "signed"), the draft with
// its sources and review resolutions, physician-entered values, missing-data conditions (scenarios) and the revision.
// Rules: a write is only reported as saved if it was read back intact; an unreadable record is reported, never
// silently replaced with default findings; "Reset" (demo) is the only thing that removes a record.
import { defaultScenarios, getPatient, TODAY } from "./fixtures";
import type { Draft, PatientKey, Phase, Scenarios, SegState, State, Tab } from "./types";

export const VERSION = 2;
export const storageKey = (patient: PatientKey) => `aetheris-encounter-preview:v${VERSION}:${patient}:${patient}-${TODAY}`;

export interface SavedRecord {
  version: number; patient: PatientKey; savedAt: string;
  phase: Phase; wall: number; elapsed: number; segs: SegState[]; editedTranscript: string | null;
  draft: Draft | null; serverRevision: number; manual: State["manual"]; tab: Tab; scenarios: Scenarios;
  counts: State["counts"]; imaging: State["imaging"];
}
export type SaveOutcome = { ok: true } | { ok: false; error: string };
export type LoadOutcome = { status: "none" } | { status: "ok"; saved: SavedRecord } | { status: "invalid"; reason: string };

export function toRecord(s: State, savedAt: string): SavedRecord {
  return { version: VERSION, patient: s.patient, savedAt, phase: s.phase, wall: s.wall, elapsed: s.elapsed, segs: s.segs,
    editedTranscript: s.editedTranscript, draft: s.draft, serverRevision: s.serverRevision, manual: s.manual, tab: s.tab,
    scenarios: s.scenarios, counts: s.counts, imaging: s.imaging };
}

export function saveDraft(s: State, savedAt = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })): SaveOutcome {
  try {
    const key = storageKey(s.patient);
    const payload = JSON.stringify(toRecord(s, savedAt));
    localStorage.setItem(key, payload);
    if (localStorage.getItem(key) !== payload) return { ok: false, error: "The browser did not keep the saved draft (read-back differed)." };
    return { ok: true };
  } catch (e) {
    return { ok: false, error: `This browser could not store the draft (${e instanceof Error ? e.name : "storage error"}). Your edits are still on screen but are NOT saved.` };
  }
}

const PHASES: Phase[] = ["start", "dictating", "paused", "finalizing", "drafted", "signed"];
const isObj = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);

/** Structural check. Anything odd is rejected as a whole: a half-valid record must never become a half-valid encounter. */
export function validate(raw: unknown, patient: PatientKey): LoadOutcome {
  if (!isObj(raw)) return { status: "invalid", reason: "not an object" };
  if (raw.version !== VERSION) return { status: "invalid", reason: "different version" };
  if (raw.patient !== patient) return { status: "invalid", reason: "belongs to another patient" };
  if (!PHASES.includes(raw.phase as Phase)) return { status: "invalid", reason: "unknown phase" };
  const script = getPatient(patient).script;
  if (!Array.isArray(raw.segs) || !raw.segs.every((g) => isObj(g) && Number.isInteger(g.id) && (g.id as number) >= 0 && (g.id as number) < script.length && (g.state === "final" || g.state === "provisional")))
    return { status: "invalid", reason: "bad transcript segments" };
  if (typeof raw.wall !== "number" || typeof raw.elapsed !== "number" || typeof raw.serverRevision !== "number") return { status: "invalid", reason: "bad counters" };
  if (!isObj(raw.manual) || typeof raw.manual.iopOd !== "string" || typeof raw.manual.iopOs !== "string" || typeof raw.manual.notObtained !== "boolean") return { status: "invalid", reason: "bad manual values" };
  if (!isObj(raw.scenarios) || Object.keys(defaultScenarios).some((k) => typeof raw.scenarios === "object" && typeof (raw.scenarios as Record<string, unknown>)[k] !== "boolean")) return { status: "invalid", reason: "bad scenarios" };
  if (!isObj(raw.counts) || !isObj(raw.imaging)) return { status: "invalid", reason: "bad counts or imaging" };
  if (raw.editedTranscript !== null && typeof raw.editedTranscript !== "string") return { status: "invalid", reason: "bad transcript" };
  const d = raw.draft;
  if (d !== null) {
    if (!isObj(d) || !isObj(d.fields) || !Array.isArray(d.review) || !Array.isArray(d.history) || typeof d.revision !== "number" || typeof d.valid !== "boolean") return { status: "invalid", reason: "bad draft" };
    for (const key of Object.keys(getPatient(patient).draft.fields)) {
      const f = (d.fields as Record<string, unknown>)[key];
      if (!isObj(f) || (f.value !== null && typeof f.value !== "string") || typeof f.source !== "string") return { status: "invalid", reason: `bad field ${key}` };
    }
  }
  if ((raw.phase === "drafted" || raw.phase === "signed") && d === null) return { status: "invalid", reason: "phase needs a draft" };
  return { status: "ok", saved: raw as unknown as SavedRecord };
}

export function loadDraft(patient: PatientKey): LoadOutcome {
  try {
    const raw = localStorage.getItem(storageKey(patient));
    if (raw === null) return { status: "none" };
    return validate(JSON.parse(raw), patient);
  } catch { return { status: "invalid", reason: "unreadable" }; }
}

export function clearDraft(patient: PatientKey): boolean {
  try { localStorage.removeItem(storageKey(patient)); return true; } catch { return false; }
}
