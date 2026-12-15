// Save/resume for the SYNTHETIC encounter, kept in this browser only (localStorage), with compare-and-set writes.
//
// Identity, kept apart on purpose:
//   patient        which patient (part of the storage key)
//   encounterId    which encounter (random; a demo reset starts a NEW one, so a window from before the reset cannot come back)
//   rev            storage revision: +1 on every successful write; a window may only write if its rev is still the stored one
//   draft.revision the clinical draft revision (in the note), unrelated to storage
//   phase "signed" terminal: once the stored record is signed, no write except an explicit reset is accepted
//   request id     per async request in the reducer (epoch + reqId), unrelated to storage
//
// Atomicity: localStorage has no compare-and-set, so every writer runs read -> compare -> write -> read-back inside ONE
// exclusive Web Lock ("aetheris-encounter-store"), shared by all windows of the origin. Only this module writes the keys.
// Without Web Locks (old browsers) writes are REFUSED (work stays on screen, nothing is reported as saved).
// `storage` events only tell other windows early; they are never the protection.
import { defaultScenarios, getPatient, TODAY } from "./fixtures";
import type { ConflictKind, Draft, PatientKey, Phase, Scenarios, SegState, State, Sync, Tab } from "./types";

export const VERSION = 3;
export const LOCK_NAME = "aetheris-encounter-store";
export const storageKey = (patient: PatientKey) => `aetheris-encounter-preview:v${VERSION}:${patient}:${patient}-${TODAY}`;

export interface SavedRecord {
  version: number; patient: PatientKey; savedAt: string; encounterId: string; rev: number;
  phase: Phase; wall: number; elapsed: number; segs: SegState[]; editedTranscript: string | null;
  draft: Draft | null; serverRevision: number; manual: State["manual"]; tab: Tab; scenarios: Scenarios;
  counts: State["counts"]; imaging: State["imaging"];
}
/** What a demo reset leaves behind: no clinical content, only the new identity (so stale windows are detected). */
export interface Tombstone { version: number; patient: PatientKey; encounterId: string; rev: number; tombstone: true; mode: "start" | "reference" }
export type Identity = { encounterId: string; rev: number; mode?: "start" | "reference" };
export type LoadOutcome =
  | { status: "none"; identity: Identity | null }
  | { status: "ok"; saved: SavedRecord }
  | { status: "invalid"; reason: string }
  | { status: "unavailable" };   // the browser refuses access to storage at all: nothing can be read or saved
export type CommitResult =
  | { ok: true; rev: number }
  | { ok: false; reason: "conflict"; kind: ConflictKind }
  | { ok: false; reason: "storage" | "unavailable"; error: string };

export const newId = (): string =>
  typeof crypto !== "undefined" && typeof crypto.randomUUID === "function" ? crypto.randomUUID() : `e-${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
export const newSync = (): Sync => ({ encounterId: newId(), rev: 0, conflict: null });
export const syncOf = (id: Identity | null): Sync => (id ? { encounterId: id.encounterId, rev: id.rev, conflict: null } : newSync());

export function toRecord(s: State, savedAt: string): SavedRecord {
  return { version: VERSION, patient: s.patient, savedAt, encounterId: s.sync.encounterId, rev: s.sync.rev, phase: s.phase, wall: s.wall, elapsed: s.elapsed, segs: s.segs,
    editedTranscript: s.editedTranscript, draft: s.draft, serverRevision: s.serverRevision, manual: s.manual, tab: s.tab,
    scenarios: s.scenarios, counts: s.counts, imaging: s.imaging };
}

const isObj = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);
const storageErr = (e: unknown) => `This browser could not store the record (${e instanceof Error ? e.name : "storage error"}). Your edits are still on screen but are NOT saved.`;

/** Just enough of the stored value to decide a write: identity, signed or not, reset marker. null = nothing stored. "corrupt" = unreadable. */
type Peek = { encounterId: string; rev: number; signed: boolean; tombstone: boolean } | null | "corrupt";
function peekRaw(raw: string | null): Peek {
  if (raw === null) return null;
  try {
    const v: unknown = JSON.parse(raw);
    if (!isObj(v) || typeof v.encounterId !== "string" || !Number.isInteger(v.rev)) return "corrupt";
    return { encounterId: v.encounterId, rev: v.rev as number, signed: v.phase === "signed", tombstone: v.tombstone === true };
  } catch { return "corrupt"; }
}
/** For the `storage` event: what another window just wrote, as a conflict kind (or null if it is this window's own identity). */
export function remoteKind(raw: string | null, mine: Sync): ConflictKind | null {
  const p = peekRaw(raw);
  if (p === null) return "reset";                                   // key removed elsewhere
  if (p === "corrupt") return "updated";
  if (p.encounterId === mine.encounterId && p.rev === mine.rev) return null;
  return p.signed ? "signed" : p.tombstone ? "reset" : "updated";
}

/** Read, compare, write, read back. NOT atomic by itself: call it only through `commit` (under the lock) or in a single-threaded test. */
export function commitSync(s: State, savedAt: string): CommitResult {
  try {
    const key = storageKey(s.patient);
    const cur = peekRaw(localStorage.getItem(key));
    if (cur === null || cur === "corrupt") {
      if (s.sync.rev !== 0) return { ok: false, reason: "conflict", kind: cur === null ? "reset" : "updated" };   // it existed when we read it, now it does not
    } else {
      if (cur.signed) return { ok: false, reason: "conflict", kind: "signed" };                                       // signed is terminal
      if (cur.encounterId !== s.sync.encounterId) return { ok: false, reason: "conflict", kind: cur.tombstone ? "reset" : "updated" };
      if (cur.rev !== s.sync.rev) return { ok: false, reason: "conflict", kind: "updated" };
    }
    const rev = s.sync.rev + 1;
    const payload = JSON.stringify({ ...toRecord(s, savedAt), rev });
    localStorage.setItem(key, payload);
    if (localStorage.getItem(key) !== payload) return { ok: false, reason: "storage", error: "The browser did not keep the record (read-back differed). Your edits are still on screen but are NOT saved." };
    return { ok: true, rev };
  } catch (e) { return { ok: false, reason: "storage", error: storageErr(e) }; }
}

/** Demo reset: an explicit, unconditional replacement by a tombstone with a NEW encounter id. Stale windows then conflict. */
export function resetSync(patient: PatientKey, mode: "start" | "reference"): { ok: true; sync: Sync } | { ok: false; error: string; sync: Sync } {
  const next = newId();
  try {
    const key = storageKey(patient);
    const cur = peekRaw(localStorage.getItem(key));
    const rev = cur && cur !== "corrupt" ? cur.rev + 1 : 1;
    const t: Tombstone = { version: VERSION, patient, encounterId: next, rev, tombstone: true, mode };
    const payload = JSON.stringify(t);
    localStorage.setItem(key, payload);
    if (localStorage.getItem(key) !== payload) throw new Error("read-back differed");
    return { ok: true, sync: { encounterId: next, rev, conflict: null } };
  } catch (e) {
    return { ok: false, error: `This browser could not clear the stored record (${e instanceof Error ? e.message : "error"}). The screen was reset, but a reload may bring the old record back.`, sync: { encounterId: next, rev: 0, conflict: null } };
  }
}

const hasLocks = () => typeof navigator !== "undefined" && !!navigator.locks && typeof navigator.locks.request === "function";
const NO_LOCKS = "This browser cannot coordinate several windows safely (no Web Locks), so saving is turned off to protect signed records. Your edits stay on screen.";
const underLock = <T,>(fn: () => T): Promise<T> => navigator.locks.request(LOCK_NAME, { mode: "exclusive" }, () => fn()) as Promise<T>;

export async function commit(s: State, savedAt: string): Promise<CommitResult> {
  if (!hasLocks()) return { ok: false, reason: "unavailable", error: NO_LOCKS };
  try { return await underLock(() => commitSync(s, savedAt)); } catch (e) { return { ok: false, reason: "storage", error: storageErr(e) }; }
}
export async function reset(patient: PatientKey, mode: "start" | "reference") {
  if (!hasLocks()) return { ok: false as const, error: NO_LOCKS, sync: newSync() };
  try { return await underLock(() => resetSync(patient, mode)); } catch (e) { return { ok: false as const, error: storageErr(e), sync: newSync() }; }
}

const PHASES: Phase[] = ["start", "dictating", "paused", "finalizing", "drafted", "signed"];

/** Structural check. Anything odd is rejected as a whole: a half-valid record must never become a half-valid encounter. */
export function validate(raw: unknown, patient: PatientKey): LoadOutcome {
  if (!isObj(raw)) return { status: "invalid", reason: "not an object" };
  if (raw.version !== VERSION) return { status: "invalid", reason: "different version" };
  if (raw.patient !== patient) return { status: "invalid", reason: "belongs to another patient" };
  if (typeof raw.encounterId !== "string" || !raw.encounterId || !Number.isInteger(raw.rev) || (raw.rev as number) < 0) return { status: "invalid", reason: "bad identity" };
  if (raw.tombstone === true) return { status: "none", identity: { encounterId: raw.encounterId, rev: raw.rev as number, mode: raw.mode === "reference" ? "reference" : "start" } };
  if (!PHASES.includes(raw.phase as Phase)) return { status: "invalid", reason: "unknown phase" };
  const script = getPatient(patient).script;
  if (!Array.isArray(raw.segs) || !raw.segs.every((g) => isObj(g) && Number.isInteger(g.id) && (g.id as number) >= 0 && (g.id as number) < script.length && (g.state === "final" || g.state === "provisional")))
    return { status: "invalid", reason: "bad transcript segments" };
  if (typeof raw.wall !== "number" || typeof raw.elapsed !== "number" || typeof raw.serverRevision !== "number") return { status: "invalid", reason: "bad counters" };
  if (!isObj(raw.manual) || typeof raw.manual.iopOd !== "string" || typeof raw.manual.iopOs !== "string" || typeof raw.manual.notObtained !== "boolean") return { status: "invalid", reason: "bad manual values" };
  if (!isObj(raw.scenarios) || Object.keys(defaultScenarios).some((k) => typeof (raw.scenarios as Record<string, unknown>)[k] !== "boolean")) return { status: "invalid", reason: "bad scenarios" };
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
    let raw: string | null;
    try { raw = localStorage.getItem(storageKey(patient)); } catch { return { status: "unavailable" }; }
    if (raw === null) return { status: "none", identity: null };
    return validate(JSON.parse(raw), patient);
  } catch { return { status: "invalid", reason: "unreadable" }; }
}
