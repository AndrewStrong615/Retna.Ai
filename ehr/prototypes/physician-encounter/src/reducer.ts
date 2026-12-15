// All encounter state and every transition live here, in one pure reducer: one source of truth for the draft
// revision, patient, review state and edited values. Async work (draft, save, sign) is started by effects in App.tsx;
// their results come back as actions carrying the epoch and request id they were started with, so a late result for
// another patient or an older request is ignored here and can never touch the current encounter.
import { defaultScenarios, getPatient } from "./fixtures";
import { newSync, syncOf, type Identity, type SavedRecord } from "./store";
import { patientOf, finalText, pendingSegments, scriptComplete, blockers, draftUsable } from "./selectors";
import type { ConflictKind, Dialog, Draft, DraftSpec, Eye, Field, HistoryEntry, PatientKey, Rescued, ReviewItem, Scenarios, State, Sync, Tab } from "./types";

export type Action =
  | { type: "COUNT"; what: "clicks" | "keys" | "nav" }
  | { type: "DICTATE_START" } | { type: "DICTATE_PAUSE" } | { type: "DICTATE_FINISH" } | { type: "TICK" }
  | { type: "GEN_DONE"; epoch: number; reqId: number; draft: DraftSpec; revision: number }
  | { type: "GEN_FAILED"; epoch: number; reqId: number; kind: "failed" | "unsupported"; message: string }
  | { type: "GEN_RETRY" }
  | { type: "EDIT_FIELD"; key: string; value: string }
  | { type: "RESOLVE"; id: string; choice: number }
  | { type: "SELECT_FIELD"; key: string | null }
  | { type: "SET_TAB"; tab: Tab } | { type: "DIALOG"; dialog: Dialog }
  | { type: "EDIT_TRANSCRIPT"; text: string } | { type: "REVERT_TRANSCRIPT" } | { type: "RECONCILE" }
  | { type: "SAVE_START"; exit?: boolean }
  | { type: "SAVE_DONE"; epoch: number; reqId: number; at: string; rev?: number }
  | { type: "SAVE_FAILED"; epoch: number; reqId: number; error: string }
  | { type: "RESUME_FROM_EXIT" }
  | { type: "SIGN_SUBMIT" }
  | { type: "SIGN_DONE"; epoch: number; reqId: number; rev?: number }
  | { type: "SIGN_FAILED"; epoch: number; reqId: number; kind: "rejected" | "stale" | "storage"; message: string }
  | { type: "REFRESH_REVISION" }
  | { type: "NEXT_PATIENT"; saved?: SavedRecord; notice?: string; identity?: Identity | null } | { type: "SWITCH"; patient: PatientKey; saved?: SavedRecord; notice?: string; identity?: Identity | null }
  | { type: "CONFLICT"; epoch: number; kind: ConflictKind; source: "save" | "sign" | "remote" }
  | { type: "LOAD_LATEST"; saved?: SavedRecord; notice?: string; identity?: Identity | null }
  | { type: "DISMISS_RESCUED" } | { type: "DISMISS_NOTICE" }
  | { type: "RESET"; sync?: Sync; notice?: string } | { type: "LOAD_REFERENCE"; sync?: Sync; notice?: string }
  | { type: "SET_SCENARIO"; key: keyof Scenarios; value: boolean }
  | { type: "IMAGING"; patch: Partial<State["imaging"]> }
  | { type: "MANUAL"; field: "iopOd" | "iopOs"; value: string } | { type: "NOT_OBTAINED" }
;

const emptySave = { status: "saved", at: null, reqId: 0 } as const;

export function emptyState(patient: PatientKey, epoch: number, scenarios: Scenarios, sync: Sync = newSync()): State {
  return {
    epoch, sync, rescued: null, patient, scenarios, phase: "start", wall: 0, elapsed: 0, segs: [], editedTranscript: null,
    gen: { status: "idle", reqId: 0 }, draft: null, serverRevision: 1,
    manual: { iopOd: "", iopOs: "", notObtained: false },
    save: { ...emptySave }, sign: { status: "idle", reqId: 0 }, tab: "draft", selected: null, dialog: null,
    imaging: { eye: "OD", priorId: null, crossEye: false, otherEyeStudy: null }, notice: null, exited: false, exitAfterSave: false,
    counts: { clicks: 0, keys: 0, nav: 0, decisions: 0 }, clock: 0,
  };
}

export function buildDraft(spec: DraftSpec, revision: number, previous?: Draft | null): Draft {
  const fields: Record<string, Field> = {};
  for (const [key, f] of Object.entries(spec.fields)) {
    fields[key] = { key, value: f.value, source: f.source, originalValue: f.value, originalSource: f.source, evidence: f.evidence };
  }
  let kept = 0;
  const history: HistoryEntry[] = [];
  // Re-generation never silently overwrites the physician's own edits: they are applied on top of the new draft.
  if (previous) {
    for (const old of Object.values(previous.fields)) {
      if (old.source === "physician" && fields[old.key]) {
        fields[old.key] = { ...fields[old.key], value: old.value, source: "physician" };
        kept++;
      }
    }
    history.push(...previous.history);
  }
  const review: ReviewItem[] = spec.review.map((r) => {
    const old = previous?.review.find((x) => x.id === r.id);
    const keep = old?.resolution && fields[r.field].value === old.resolution.value && fields[r.field].source === "physician";
    return { ...r, resolution: keep ? old!.resolution : null };
  });
  return { revision, fields, review, history, valid: true, reconciled: false, keptEdits: kept };
}

/** Rebuild an encounter from a validated saved record on top of the patient's EMPTY state (never the reference draft),
 *  so nothing that was not saved (a default finding, a normal measurement) can appear. */
export function hydrate(base: State, saved: SavedRecord, notice: string | null = null): State {
  const phase = saved.phase === "dictating" || saved.phase === "finalizing" ? "paused" : saved.phase; // never resume recording by itself
  return {
    ...base, sync: { encounterId: saved.encounterId, rev: saved.rev, conflict: null }, scenarios: saved.scenarios, phase, wall: saved.wall, elapsed: saved.elapsed, segs: saved.segs,
    editedTranscript: saved.editedTranscript, draft: saved.draft, serverRevision: saved.serverRevision, manual: saved.manual,
    tab: saved.tab, counts: saved.counts, imaging: saved.imaging, notice,
    sign: { status: phase === "signed" ? "signed" : "idle", reqId: 0 }, save: { status: "saved", at: saved.savedAt, reqId: 0 },
  };
}

/** Per-encounter demo conditions reset when another patient opens; only the cosmetic long-text switch is global. */
const freshScenarios = (s: Scenarios): Scenarios => ({ ...defaultScenarios, longText: s.longText });

/** The screen the reference shows: dictation finished, draft ready, one review item outstanding. */
export function referenceState(patient: PatientKey = "mitchell", scenarios: Scenarios = defaultScenarios, epoch = 0, sync?: Sync): State {
  const p = getPatient(patient);
  const s = emptyState(patient, epoch, scenarios, sync);
  return {
    ...s, phase: "drafted", elapsed: p.script[p.script.length - 1].startAt + 4, wall: 40,
    segs: p.script.map((g) => ({ id: g.id, state: "final" as const, appearedWall: 0 })),
    draft: buildDraft(p.draft, 1), serverRevision: scenarios.staleRevision ? 2 : 1,
  };
}

export const initialState = (): State => referenceState();

const touch = (s: State, patch: Partial<State>): State => ({ ...s, ...patch, save: s.save.status === "saved" || s.save.status === "failed" ? { ...s.save, status: "dirty" } : s.save });

function setField(d: Draft, key: string, value: string | null, by: "physician" | "review", kind: string): Draft {
  const f = d.fields[key];
  if (!f) return d;
  // One history entry per field: repeated keystrokes on the same field update it instead of adding noise.
  const history = [...d.history];
  const idx = history.findIndex((h) => h.field === key && h.by === by && h.kind === kind);
  if (idx >= 0) history[idx] = { ...history[idx], to: value };
  else history.push({ field: key, from: f.value, to: value, by, kind });
  return { ...d, fields: { ...d.fields, [key]: { ...f, value, source: "physician" } }, history };
}

function reduce(s: State, a: Action): State {
  switch (a.type) {
    case "COUNT": return { ...s, counts: { ...s.counts, [a.what]: s.counts[a.what] + 1 } };
    case "SET_SCENARIO": {
      const scenarios = { ...s.scenarios, [a.key]: a.value };
      let n: State = { ...s, scenarios };
      // staleRevision acts on an existing draft immediately (another session moved the chart on).
      if (a.key === "staleRevision" && n.draft) n = { ...n, serverRevision: a.value ? n.draft.revision + 1 : n.draft.revision };
      return n;
    }
    case "DICTATE_START": {
      if (s.phase === "dictating" || s.phase === "finalizing" || s.phase === "signed") return s;
      if (scriptComplete(s) && s.phase !== "paused") return s; // nothing left to dictate in the demo script
      // Resuming after a draft exists: the draft is kept, flagged as out of date, never overwritten silently.
      const draft = s.draft && !scriptComplete(s) ? { ...s.draft, valid: false } : s.draft;
      return touch(s, { phase: "dictating", draft, gen: { ...s.gen, status: "idle", error: undefined } });
    }
    case "DICTATE_PAUSE": return s.phase === "dictating" ? { ...s, phase: "paused" } : s;
    case "DICTATE_FINISH": {
      if (s.phase !== "dictating" && s.phase !== "paused") return s; // repeated Finish clicks are no-ops
      return { ...s, phase: "finalizing" };
    }
    case "TICK": {
      if (s.phase !== "dictating" && s.phase !== "paused" && s.phase !== "finalizing") return s;
      const script = patientOf(s).script;
      const wall = s.wall + 1;
      const elapsed = s.phase === "dictating" ? s.elapsed + 1 : s.elapsed;
      let segs = s.segs.map((g) => (g.state === "provisional" && wall - g.appearedWall >= script[g.id].latency ? { ...g, state: "final" as const } : g));
      if (s.phase === "dictating") {
        for (const g of script) if (g.startAt <= elapsed && !segs.some((x) => x.id === g.id)) segs = [...segs, { id: g.id, state: "provisional", appearedWall: wall }];
      }
      let n: State = { ...s, wall, elapsed, segs };
      // Draft creation starts only when EVERY pending segment is final, exactly once per Finish.
      if (n.phase === "finalizing" && n.gen.status === "idle" && pendingSegments(n) === 0) {
        n = { ...n, clock: n.clock + 1, gen: { status: "running", reqId: n.clock + 1 } };
      }
      return n;
    }
    case "GEN_RETRY": {
      if (s.gen.status === "running") return s;
      return { ...s, clock: s.clock + 1, gen: { status: "running", reqId: s.clock + 1 }, phase: s.phase === "drafted" ? "drafted" : "finalizing" };
    }
    case "GEN_DONE": {
      if (a.epoch !== s.epoch || a.reqId !== s.gen.reqId || s.gen.status !== "running") return s;
      const draft = buildDraft(a.draft, a.revision, s.draft);
      return touch(s, { phase: "drafted", gen: { status: "idle", reqId: s.gen.reqId }, draft, serverRevision: s.scenarios.staleRevision ? a.revision + 1 : a.revision, editedTranscript: null });
    }
    case "GEN_FAILED": {
      if (a.epoch !== s.epoch || a.reqId !== s.gen.reqId) return s;
      const scenarios = a.kind === "failed" ? { ...s.scenarios, genFailure: false } : s.scenarios;
      return { ...s, scenarios, gen: { status: "failed", reqId: s.gen.reqId, error: a.message, kind: a.kind }, phase: s.draft ? "drafted" : "finalizing" };
    }
    case "EDIT_FIELD": {
      if (!s.draft || s.phase === "signed") return s;
      const v = a.value.trim() === "" ? null : a.value;
      let draft = setField(s.draft, a.key, v, "physician", "edit");
      // Editing the field a review item is about IS the decision: correct (new text) or remove (cleared).
      const item = draft.review.find((r) => r.field === a.key);
      let decisions = s.counts.decisions;
      if (item) {
        if (!item.resolution) decisions++;
        draft = { ...draft, review: draft.review.map((r) => (r.id === item.id ? { ...r, resolution: { kind: v === null ? "remove" : "correct", value: v } } : r)) };
      }
      return touch(s, { draft, counts: { ...s.counts, decisions } });
    }
    case "RESOLVE": {
      if (!s.draft || s.phase === "signed") return s;
      const item = s.draft.review.find((r) => r.id === a.id);
      const choice = item?.choices[a.choice];
      if (!item || !choice) return s;
      const cur = s.draft.fields[item.field].value;
      const kind = choice.value === null ? "remove" : choice.value === cur ? "confirm" : "correct";
      let draft = s.draft;
      if (choice.value !== cur) draft = setField(draft, item.field, choice.value, "review", kind);
      draft = { ...draft, review: draft.review.map((r) => (r.id === item.id ? { ...r, resolution: { kind, value: choice.value } } : r)) };
      return touch(s, { draft, counts: { ...s.counts, decisions: s.counts.decisions + (item.resolution ? 0 : 1) } });
    }
    case "SELECT_FIELD": return { ...s, selected: a.key };
    case "SET_TAB": return { ...s, tab: a.tab };
    case "DIALOG": return { ...s, dialog: a.dialog };
    case "EDIT_TRANSCRIPT": {
      if (s.phase === "signed") return s;
      const draft = s.draft ? { ...s.draft, valid: false, reconciled: false } : s.draft;
      return touch(s, { editedTranscript: a.text, draft, gen: { status: "idle", reqId: s.gen.reqId } });
    }
    case "REVERT_TRANSCRIPT": {
      const draft = s.draft ? { ...s.draft, valid: true, reconciled: false } : s.draft;
      return touch(s, { editedTranscript: null, draft, gen: { status: "idle", reqId: s.gen.reqId } });
    }
    case "RECONCILE": {
      if (!s.draft) return s;
      const history = [...s.draft.history, { field: "transcript", from: null, to: null, by: "physician" as const, kind: "reconciled" }];
      return touch(s, { draft: { ...s.draft, reconciled: true, history }, gen: { status: "idle", reqId: s.gen.reqId } });
    }
    case "SAVE_START": {
      if (s.save.status === "saving" || s.sync.conflict) return s;   // a window in conflict never writes until it loads the latest version
      return { ...s, clock: s.clock + 1, save: { ...s.save, status: "saving", reqId: s.clock + 1, error: undefined }, exited: false, exitAfterSave: !!a.exit };
    }
    case "SAVE_DONE": {
      if (a.epoch !== s.epoch || a.reqId !== s.save.reqId) return s;
      return { ...s, sync: { ...s.sync, rev: a.rev ?? s.sync.rev }, save: { status: "saved", at: a.at, reqId: s.save.reqId }, exited: s.exitAfterSave, exitAfterSave: false };
    }
    case "SAVE_FAILED": {
      if (a.epoch !== s.epoch || a.reqId !== s.save.reqId) return s;
      return { ...s, exitAfterSave: false, scenarios: { ...s.scenarios, saveFailure: false }, save: { ...s.save, status: "failed", error: a.error } };
    }
    case "RESUME_FROM_EXIT": return { ...s, exited: false };
    case "SIGN_SUBMIT": {
      if (s.sign.status === "submitting" || s.sign.status === "signed" || blockers(s).length) return s;
      return { ...s, clock: s.clock + 1, sign: { status: "submitting", reqId: s.clock + 1 } };
    }
    case "SIGN_DONE": {
      if (a.epoch !== s.epoch || a.reqId !== s.sign.reqId) return s;
      return { ...s, sync: { ...s.sync, rev: a.rev ?? s.sync.rev }, phase: "signed", dialog: null, sign: { status: "signed", reqId: s.sign.reqId }, save: { ...s.save, status: "saved" } };
    }
    case "SIGN_FAILED": {
      if (a.epoch !== s.epoch || a.reqId !== s.sign.reqId) return s;
      const scenarios = a.kind === "rejected" ? { ...s.scenarios, signRejection: false } : s.scenarios;
      return { ...s, scenarios, sign: { status: a.kind, reqId: s.sign.reqId, error: a.message } };
    }
    case "REFRESH_REVISION": {
      if (!s.draft) return s;
      // Edits stay; only the revision the draft is based on moves up.
      return touch(s, { draft: { ...s.draft, revision: s.serverRevision }, scenarios: { ...s.scenarios, staleRevision: false }, sign: { status: "idle", reqId: s.sign.reqId } });
    }
    case "MANUAL": return touch(s, { manual: { ...s.manual, [a.field]: a.value, notObtained: false } });
    case "NOT_OBTAINED": return touch(s, { manual: { iopOd: "", iopOs: "", notObtained: true } });
    case "IMAGING": return { ...s, imaging: { ...s.imaging, ...a.patch } };
    case "NEXT_PATIENT": {
      if (s.phase !== "signed") return s;
      const next: PatientKey = s.patient === "mitchell" ? "okafor" : "mitchell";
      return openRecord(s, next, a.saved, a.notice, a.identity);
    }
    case "SWITCH": return openRecord(s, a.patient, a.saved, a.notice, a.identity);
    case "CONFLICT": {
      if (a.epoch !== s.epoch) return s;
      const conflict: ConflictKind = s.sync.conflict === "signed" ? "signed" : a.kind;   // "signed elsewhere" is never downgraded
      const failed = s.save.status === "saving" ? { ...s.save, status: "failed" as const, error: "Not saved: this encounter changed in another window." } : s.save;
      return { ...s, sync: { ...s.sync, conflict }, save: failed, exitAfterSave: false, exited: false,
        sign: s.sign.status === "submitting" ? { status: "idle", reqId: s.sign.reqId } : s.sign, dialog: s.dialog === "sign" ? null : s.dialog };
    }
    case "LOAD_LATEST": {
      // The physician asked for it. Local entries that differ from the stored record are listed (never merged, never lost silently).
      const rescued = unsavedEntries(s, a.saved);
      const opened = openRecord(s, s.patient, a.saved, a.notice, a.identity, s.scenarios);
      return { ...opened, rescued: rescued.length ? rescued : null };
    }
    case "DISMISS_RESCUED": return { ...s, rescued: null };
    case "DISMISS_NOTICE": return { ...s, notice: null };
    case "RESET": return { ...emptyState(s.patient, s.epoch + 1, s.scenarios, a.sync), clock: s.clock, notice: a.notice ?? null };
    case "LOAD_REFERENCE": return { ...referenceState(s.patient, s.scenarios, s.epoch + 1, a.sync), clock: s.clock, notice: a.notice ?? null };
    default: return s;
  }
}

/** Actions that stay possible on a SIGNED encounter: looking around, and leaving it. Nothing clinical can change. */
/** Open a patient's stored encounter: from the EMPTY state plus the record; a reset marker opens an empty or reference encounter. */
function openRecord(s: State, patient: PatientKey, saved: SavedRecord | undefined, notice: string | undefined, identity: Identity | null | undefined, scenarios?: Scenarios): State {
  const sc = scenarios ?? freshScenarios(s.scenarios);
  const epoch = s.epoch + 1;
  if (saved) return hydrate({ ...emptyState(patient, epoch, sc), clock: s.clock }, saved, notice ?? null);
  const sync = syncOf(identity ?? null);
  const base = identity?.mode === "reference" ? referenceState(patient, sc, epoch, sync) : emptyState(patient, epoch, sc, sync);
  return { ...base, clock: s.clock, notice: notice ?? null };
}
/** This window's physician-entered values that differ from what the stored record holds (so none is silently dropped). */
function unsavedEntries(s: State, saved: SavedRecord | undefined): Rescued[] {
  const out: Rescued[] = [];
  if (s.draft) for (const f of Object.values(s.draft.fields)) {
    if (f.source !== "physician") continue;
    const stored = saved?.draft?.fields[f.key];
    if (!stored || stored.value !== f.value) out.push({ field: f.key, value: f.value });
  }
  if (s.manual.iopOd && saved?.manual.iopOd !== s.manual.iopOd) out.push({ field: "iop_od", value: s.manual.iopOd });
  if (s.manual.iopOs && saved?.manual.iopOs !== s.manual.iopOs) out.push({ field: "iop_os", value: s.manual.iopOs });
  return out;
}

const SIGNED_OK = new Set<Action["type"]>(["COUNT", "SET_TAB", "DIALOG", "SELECT_FIELD", "IMAGING", "NEXT_PATIENT", "SWITCH", "RESET", "LOAD_REFERENCE", "DISMISS_NOTICE", "DISMISS_RESCUED", "CONFLICT", "LOAD_LATEST"]);
/** While a signature request is in flight the note is frozen too, so what is signed is what is on screen. */
const FROZEN_WHILE_SIGNING = new Set<Action["type"]>(["EDIT_FIELD", "RESOLVE", "MANUAL", "NOT_OBTAINED", "EDIT_TRANSCRIPT", "REVERT_TRANSCRIPT", "RECONCILE", "DICTATE_START", "DICTATE_PAUSE", "DICTATE_FINISH", "GEN_RETRY", "REFRESH_REVISION", "SAVE_START"]);
const DISPLAY_ONLY_SCENARIOS = new Set<keyof Scenarios>(["longText", "noPriorImaging"]);

/** Single entry point. The lock lives here, not only in the UI, so no code path can mutate a signed record. */
export function reducer(s: State, a: Action): State {
  if (s.phase === "signed") {
    if (a.type === "SET_SCENARIO") return DISPLAY_ONLY_SCENARIOS.has(a.key) ? reduce(s, a) : s;
    if (!SIGNED_OK.has(a.type)) return s;
  } else if (s.sign.status === "submitting") {
    if (FROZEN_WHILE_SIGNING.has(a.type)) return s;
    if (a.type === "SET_SCENARIO" && !DISPLAY_ONLY_SCENARIOS.has(a.key)) return s;
  }
  return reduce(s, a);
}

export { finalText, draftUsable };
export type { Eye };
