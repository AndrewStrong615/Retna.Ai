import { useEffect, useMemo, useReducer, useRef, useState } from "react";
import { createMockAdapter, type EncounterAdapter } from "./adapter";
import { finalText, patientOf } from "./selectors";
import { emptyState, hydrate, reducer, referenceState } from "./reducer";
import { defaultScenarios } from "./fixtures";
import { commit, loadDraft, remoteKind, reset, storageKey, syncOf, type LoadOutcome } from "./store";
import { Dialog } from "./ui/Dialog";
import { ChartDrawer } from "./components/ChartDrawer";
import { Rail, TopBar } from "./components/Chrome";
import { DemoMenu } from "./components/DemoMenu";
import { DictationControls } from "./components/DictationControls";
import { EncounterHeader } from "./components/EncounterHeader";
import { ImagingPreview, ImagingViewer } from "./components/ImagingPreview";
import { MeasurementStrip } from "./components/MeasurementStrip";
import { NoteEditor } from "./components/NoteEditor";
import { PatientContext } from "./components/PatientContext";
import { SignBar, SignDialog } from "./components/SignBar";
import { Icon } from "./ui/Icons";
import { EyeBadge, SourceTag } from "./components/common";
import { getPatient } from "./fixtures";
import type { ConflictKind, PatientKey, State } from "./types";

function useMedia(q: string): boolean {
  const [m, setM] = useState(() => window.matchMedia(q).matches);
  useEffect(() => { const l = window.matchMedia(q); const f = () => setM(l.matches); l.addEventListener("change", f); f(); return () => l.removeEventListener("change", f); }, [q]);
  return m;
}

const unreadable = (name: string, reason: string) => `A saved draft for ${name} was found but could not be read (${reason}). It was ignored and nothing was filled in for you.`;

/** What opening a patient's stored encounter means: a record (rebuilt from the EMPTY state plus the record), a reset marker
 *  (empty or reference encounter, new identity) or nothing/unreadable (never default findings for an unreadable record). */
function restore(patient: PatientKey, out: LoadOutcome = loadDraft(patient)) {
  const name = getPatient(patient).profile.name;
  if (out.status === "ok") return { saved: out.saved, identity: null, notice: undefined, empty: false };
  if (out.status === "invalid") return { saved: undefined, identity: null, notice: unreadable(name, out.reason), empty: true };
  if (out.status === "unavailable") return { saved: undefined, identity: null, notice: "This browser does not allow storage for this page, so nothing can be saved or signed durably here. Your work stays on screen only.", empty: false };
  return { saved: undefined, identity: out.identity, notice: undefined, empty: false };
}
function init(): State {
  const r = restore("mitchell");
  const base = emptyState("mitchell", 0, defaultScenarios, syncOf(r.identity));
  if (r.saved) return hydrate(base, r.saved);
  if (r.empty) return { ...base, notice: r.notice ?? null };
  // Nothing stored (or a reference reset marker): the reference screen, with the stored identity if there is one.
  const shown = r.identity && r.identity.mode === "start" ? base : referenceState("mitchell", defaultScenarios, 0, syncOf(r.identity));
  return { ...shown, notice: r.notice ?? null };
}
const nowText = () => new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

export default function App({ adapter: injected }: { adapter?: EncounterAdapter }) {
  const adapter = useMemo(() => injected ?? createMockAdapter(), [injected]);
  const [s, d] = useReducer(reducer, undefined, init);
  const ref = useRef(s); ref.current = s;
  const [demoOpen, setDemoOpen] = useState(false);
  const [announce, setAnnounce] = useState("");
  const isWide = useMedia("(min-width: 1280px)");
  const isMid = useMedia("(min-width: 900px)");

  // Simulated clock: one tick = one second of dictation time, every 300 ms of real time.
  const running = s.phase === "dictating" || s.phase === "paused" || s.phase === "finalizing";
  useEffect(() => { if (!running) return; const t = setInterval(() => d({ type: "TICK" }), 300); return () => clearInterval(t); }, [running]);

  // Async work. Each request remembers the epoch it started in; the reducer drops results from any other epoch.
  const started = useRef(new Set<string>());
  useEffect(() => {
    if (s.gen.status !== "running") return;
    const key = `g${s.epoch}:${s.gen.reqId}`; if (started.current.has(key)) return; started.current.add(key);
    const epoch = s.epoch, reqId = s.gen.reqId;
    adapter.generateDraft({ patient: s.patient, transcript: finalText(s), scenarios: s.scenarios }).then((r) =>
      d(r.ok ? { type: "GEN_DONE", epoch, reqId, draft: r.draft, revision: r.revision } : { type: "GEN_FAILED", epoch, reqId, kind: r.kind, message: r.message }));
  }, [s.gen, s.epoch, s.patient, s.scenarios, adapter, s]);
  useEffect(() => {
    if (s.save.status !== "saving") return;
    const key = `s${s.epoch}:${s.save.reqId}`; if (started.current.has(key)) return; started.current.add(key);
    const epoch = s.epoch, reqId = s.save.reqId;
    adapter.save({ patient: s.patient, scenarios: s.scenarios }).then(async (r) => {
      if (!r.ok) return d({ type: "SAVE_FAILED", epoch, reqId, error: r.error });
      if (ref.current.epoch !== epoch) return;
      // "Saved" is only shown after the browser kept the record: compare-and-set under the shared lock, then read back.
      const w = await commit(ref.current, r.at);
      if (ref.current.epoch !== epoch) return;
      if (w.ok) d({ type: "SAVE_DONE", epoch, reqId, at: r.at, rev: w.rev });
      else if (w.reason === "conflict") d({ type: "CONFLICT", epoch, kind: w.kind, source: "save" });
      else d({ type: "SAVE_FAILED", epoch, reqId, error: w.error });
    });
  }, [s.save, s.epoch, s.patient, s.scenarios, adapter]);
  // Signing: the (simulated) server accepts, then the SIGNED record must be stored durably BEFORE the screen says signed.
  // A conflict or a storage failure leaves the encounter unsigned and editable, with a truthful message.
  useEffect(() => {
    if (s.sign.status !== "submitting") return;
    const key = `x${s.epoch}:${s.sign.reqId}`; if (started.current.has(key)) return; started.current.add(key);
    const epoch = s.epoch, reqId = s.sign.reqId;
    adapter.sign({ patient: s.patient, revision: s.draft!.revision, serverRevision: s.serverRevision, scenarios: s.scenarios }).then(async (r) => {
      if (!r.ok) return d({ type: "SIGN_FAILED", epoch, reqId, kind: r.kind, message: r.message });
      if (ref.current.epoch !== epoch) return;
      const at = nowText();
      const w = await commit(reducer(ref.current, { type: "SIGN_DONE", epoch, reqId }), at);
      if (ref.current.epoch !== epoch) return;
      if (w.ok) d({ type: "SIGN_DONE", epoch, reqId, rev: w.rev });
      else if (w.reason === "conflict") d({ type: "CONFLICT", epoch, kind: w.kind, source: "sign" });
      else d({ type: "SIGN_FAILED", epoch, reqId, kind: "storage", message: `The simulated signature was accepted, but it was NOT stored, so nothing is signed here. ${w.error}` });
    });
  }, [s.sign, s.epoch, s.patient, s.scenarios, s.draft, s.serverRevision, adapter]);

  // Another window changed the stored record: tell this one at once (early warning only; the lock + compare-and-set is the protection).
  useEffect(() => {
    const on = (e: StorageEvent) => {
      const cur = ref.current;
      if (e.storageArea !== localStorage || e.key !== null && e.key !== storageKey(cur.patient)) return;
      const kind = remoteKind(localStorage.getItem(storageKey(cur.patient)), cur.sync);
      if (kind) d({ type: "CONFLICT", epoch: cur.epoch, kind, source: "remote" });
    };
    window.addEventListener("storage", on);
    return () => window.removeEventListener("storage", on);
  }, []);

  // Physician interaction counter (clicks, typed characters, navigation keys). Demo-menu clicks are excluded.
  useEffect(() => {
    const inDemo = (t: EventTarget | null) => !!(t as HTMLElement | null)?.closest?.("[data-demo]");
    // Counted after the event finishes: a re-render in the middle of a click would reset controlled radios/checkboxes.
    const count = (what: "clicks" | "keys" | "nav") => setTimeout(() => d({ type: "COUNT", what }), 0);
    const click = (e: MouseEvent) => { if (!inDemo(e.target)) count("clicks"); };
    const key = (e: KeyboardEvent) => {
      if (inDemo(e.target) || ["Shift", "Control", "Alt", "Meta"].includes(e.key)) return;
      count(e.key.length === 1 || e.key === "Backspace" || e.key === "Delete" ? "keys" : "nav");
    };
    document.addEventListener("click", click, true); document.addEventListener("keydown", key, true);
    return () => { document.removeEventListener("click", click, true); document.removeEventListener("keydown", key, true); };
  }, []);

  // Screen-reader announcements for state changes the eye would otherwise catch visually.
  useEffect(() => {
    setAnnounce(s.phase === "drafted" ? "Draft ready for review." : s.phase === "signed" ? "Signature simulated. Record is read-only." : s.phase === "finalizing" ? "Finalizing dictation." : s.phase === "dictating" ? "Dictation started." : s.phase === "paused" ? "Dictation paused." : "");
  }, [s.phase]);
  useEffect(() => { if (s.save.status === "saved" && s.save.at && s.phase !== "signed") setAnnounce("Draft saved."); if (s.save.status === "failed") setAnnounce("Save failed. Your edits are kept on screen."); }, [s.save.status, s.save.at]);
  useEffect(() => { if (s.sign.status === "rejected" || s.sign.status === "stale" || s.sign.status === "storage") setAnnounce(s.sign.error ?? ""); }, [s.sign.status, s.sign.error]);
  useEffect(() => {
    if (s.sync.conflict) setAnnounce(s.sync.conflict === "signed" ? "This encounter was signed in another window. Your changes were not saved." : s.sync.conflict === "reset" ? "This encounter was reset in another window. Your changes were not saved." : "This encounter has been updated in another window. Review the latest version before saving.");
  }, [s.sync.conflict]);
  useEffect(() => { if (s.gen.status === "failed") setAnnounce(s.gen.error ?? ""); }, [s.gen.status, s.gen.error]);

  const p = patientOf(s).profile;
  const staleRev = !!s.draft && s.serverRevision !== s.draft.revision && s.phase !== "signed";
  const close = () => d({ type: "DIALOG", dialog: null });
  const openPatient = (patient: PatientKey | "next") => {
    const target: PatientKey = patient === "next" ? (s.patient === "mitchell" ? "okafor" : "mitchell") : patient;
    const r = restore(target);
    d(patient === "next" ? { type: "NEXT_PATIENT", saved: r.saved, notice: r.notice, identity: r.identity } : { type: "SWITCH", patient: target, saved: r.saved, notice: r.notice, identity: r.identity });
  };
  /** Explicit demo reset: a new encounter identity is stored first, so windows from before the reset cannot restore the old one. */
  const resetEncounter = (kind: "start" | "reference") => {
    const patient = s.patient;
    reset(patient, kind).then((r) => d({ type: kind === "start" ? "RESET" : "LOAD_REFERENCE", sync: r.sync, notice: r.ok ? undefined : r.error }));
  };
  const loadLatest = () => { const r = restore(s.patient); d({ type: "LOAD_LATEST", saved: r.saved, notice: r.notice, identity: r.identity }); };
  const conflictText: Record<ConflictKind, [string, string]> = {
    signed: ["This encounter was signed in another window. Your changes were not saved.", "Load signed record"],
    updated: ["This encounter has been updated in another window. Review the latest version before saving.", "Load latest version"],
    reset: ["This encounter was reset in another window. Your changes were not saved.", "Load current encounter"],
  };

  return (
    <div className="enc-root" data-patient={s.patient} data-phase={s.phase} data-epoch={s.epoch} data-testid="app">
      <Rail />
      <div className="main">
        <TopBar onDemo={() => setDemoOpen((o) => !o)} demoOpen={demoOpen} />
        {demoOpen && <DemoMenu s={s} d={d} onReset={resetEncounter} onSwitch={() => openPatient(s.patient === "mitchell" ? "okafor" : "mitchell")} />}
        <EncounterHeader s={s} d={d} isWide={isWide} isMid={isMid} />
        {s.phase === "signed" && (
          <div className="banner ok" role="status" data-testid="signed-banner">
            <Icon n="check" /><span className="grow"><b>Signed (simulated).</b> This record is read-only. No real signature or chart update happened.</span>
            <button className="btn primary" onClick={() => openPatient("next")}>Open next patient</button>
          </div>
        )}
        {s.notice && (
          <div className="banner warn" role="alert" data-testid="notice">
            <Icon n="alert" /><span className="grow">{s.notice}</span>
            <button className="btn sm" onClick={() => d({ type: "DISMISS_NOTICE" })}>Dismiss</button>
          </div>
        )}
        {s.sync.conflict && (
          <div className="banner warn" role="alert" data-testid="conflict" data-kind={s.sync.conflict}>
            <Icon n="alert" /><span className="grow"><b>{conflictText[s.sync.conflict][0]}</b> Nothing was merged. What you typed here stays on screen until you load the other version.</span>
            <button id="conflict-load" className="btn sm" onClick={loadLatest}>{conflictText[s.sync.conflict][1]}</button>
          </div>
        )}
        {s.rescued && (
          <div className="banner warn" role="status" data-testid="rescued">
            <Icon n="alert" /><span className="grow"><b>Your unsaved entries from before were not applied.</b> Re-enter them if they are still correct: {s.rescued.map((r) => `${r.field.replace(/_/g, " ")}: “${r.value ?? "(removed)"}”`).join("; ")}.</span>
            <button className="btn sm" onClick={() => d({ type: "DISMISS_RESCUED" })}>Dismiss</button>
          </div>
        )}
        {staleRev && (
          <div className="banner warn" role="alert" data-testid="stale-rev">
            <Icon n="alert" /><span className="grow"><b>The chart changed elsewhere.</b> This draft is revision {s.draft!.revision}; the chart is at {s.serverRevision}. Your edits are kept.</span>
            <button id="refresh-revision" className="btn sm" onClick={() => d({ type: "REFRESH_REVISION" })}><Icon n="refresh" size={14} />Refresh revision</button>
          </div>
        )}
        <MeasurementStrip s={s} d={d} />
        <div className="grid">
          <div className="col-left"><PatientContext s={s} /></div>
          <div className="stack"><NoteEditor s={s} d={d} /></div>
          <div className="col-right stack"><DictationControls s={s} d={d} /><ImagingPreview s={s} d={d} /></div>
        </div>
        <SignBar s={s} d={d} />
      </div>

      {s.dialog === "chart" && <ChartDrawer s={s} d={d} />}
      {s.dialog === "imaging" && <ImagingViewer s={s} d={d} />}
      {s.dialog === "sign" && s.draft && <SignDialog s={s} d={d} />}
      {s.dialog === "context" && <Dialog sheet title="Context" onClose={close}><PatientContext s={s} /></Dialog>}
      {s.dialog === "side" && <Dialog sheet title="Dictation and imaging" onClose={close}><div className="stack"><DictationControls s={s} d={d} /><ImagingPreview s={s} d={d} /></div></Dialog>}
      {s.dialog === "history" && s.draft && (
        <Dialog title="Edit history" onClose={close} footer={<button className="btn" onClick={close}>Close</button>}>
          <div className="hist">
            {s.draft.history.length === 0 ? <p className="muted">No edits yet. Everything shown came from the dictation, the technician or the assistant.</p> : (
              <table><thead><tr><th>Field</th><th>Was</th><th>Now</th><th>By</th></tr></thead><tbody>
                {s.draft.history.map((h, i) => <tr key={i}><td>{h.field.replace(/_/g, " ")}</td><td>{h.from ?? "Not documented"}</td><td>{h.to ?? "Removed"}</td><td><SourceTag source="physician" /> {h.kind}</td></tr>)}
              </tbody></table>
            )}
          </div>
        </Dialog>
      )}
      {s.exited && (
        <Dialog title="Draft saved" onClose={() => d({ type: "RESUME_FROM_EXIT" })} testId="exit-dialog" footer={<button className="btn primary" data-autofocus onClick={() => d({ type: "RESUME_FROM_EXIT" })}>Resume encounter</button>}>
          <p style={{ marginTop: 0 }}>Your draft for <b>{p.name}</b> <EyeBadge eye="OU" /> is saved in this browser only (synthetic). In the real app you would return to the worklist here.</p>
        </Dialog>
      )}
      <div className="sr-only" role="status" aria-live="polite" data-testid="announcer">{announce}</div>
    </div>
  );
}
