import { useEffect, useMemo, useReducer, useRef, useState } from "react";
import { createMockAdapter, type EncounterAdapter } from "./adapter";
import { finalText, patientOf } from "./selectors";
import { reducer, referenceState } from "./reducer";
import { clearDraft, loadDraft, saveDraft } from "./store";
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
import type { State } from "./types";

function useMedia(q: string): boolean {
  const [m, setM] = useState(() => window.matchMedia(q).matches);
  useEffect(() => { const l = window.matchMedia(q); const f = () => setM(l.matches); l.addEventListener("change", f); f(); return () => l.removeEventListener("change", f); }, [q]);
  return m;
}

function init(): State {
  const base = referenceState();
  const saved = loadDraft(base.patient);
  return saved ? { ...base, ...saved, save: { status: "saved", at: "earlier", reqId: 0 } } : base;
}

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
    adapter.save({ patient: s.patient, scenarios: s.scenarios }).then((r) => {
      if (r.ok && ref.current.epoch === epoch) saveDraft(ref.current);
      d(r.ok ? { type: "SAVE_DONE", epoch, reqId, at: r.at } : { type: "SAVE_FAILED", epoch, reqId, error: r.error });
    });
  }, [s.save, s.epoch, s.patient, s.scenarios, adapter]);
  useEffect(() => {
    if (s.sign.status !== "submitting") return;
    const key = `x${s.epoch}:${s.sign.reqId}`; if (started.current.has(key)) return; started.current.add(key);
    const epoch = s.epoch, reqId = s.sign.reqId;
    adapter.sign({ patient: s.patient, revision: s.draft!.revision, serverRevision: s.serverRevision, scenarios: s.scenarios }).then((r) =>
      d(r.ok ? { type: "SIGN_DONE", epoch, reqId } : { type: "SIGN_FAILED", epoch, reqId, kind: r.kind, message: r.message }));
  }, [s.sign, s.epoch, s.patient, s.scenarios, s.draft, s.serverRevision, adapter]);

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
  useEffect(() => { if (s.save.status === "saved" && s.save.at) setAnnounce("Draft saved."); if (s.save.status === "failed") setAnnounce("Save failed. Your edits are kept on screen."); }, [s.save.status, s.save.at]);
  useEffect(() => { if (s.sign.status === "rejected" || s.sign.status === "stale") setAnnounce(s.sign.error ?? ""); }, [s.sign.status, s.sign.error]);
  useEffect(() => { if (s.gen.status === "failed") setAnnounce(s.gen.error ?? ""); }, [s.gen.status, s.gen.error]);

  const p = patientOf(s).profile;
  const staleRev = !!s.draft && s.serverRevision !== s.draft.revision && s.phase !== "signed";
  const close = () => d({ type: "DIALOG", dialog: null });
  const clear = () => clearDraft(s.patient);

  return (
    <div className="enc-root" data-patient={s.patient} data-phase={s.phase} data-epoch={s.epoch} data-testid="app">
      <Rail />
      <div className="main">
        <TopBar onDemo={() => setDemoOpen((o) => !o)} demoOpen={demoOpen} />
        {demoOpen && <DemoMenu s={s} d={d} onClear={clear} />}
        <EncounterHeader s={s} d={d} isWide={isWide} isMid={isMid} />
        {s.phase === "signed" && (
          <div className="banner ok" role="status" data-testid="signed-banner">
            <Icon n="check" /><span className="grow"><b>Signed (simulated).</b> This record is read-only. No real signature or chart update happened.</span>
            <button className="btn primary" onClick={() => d({ type: "NEXT_PATIENT" })}>Open next patient</button>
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
