"use client";
// Right column, top: the existing on-device dictation (Whisper in a worker; audio never leaves the device) and the
// path to the draft. The state shown is the real one: nothing here is scripted.
import { useState } from "react";
import { mmss } from "@/lib/encounter/model";
import type { useEncounter } from "@/lib/encounter/useEncounter";
import type { useDictation } from "@/lib/useDictation";

type E = ReturnType<typeof useEncounter>;
export type Dict = ReturnType<typeof useDictation>;
export type Phase = "ready" | "loading" | "recording" | "paused" | "finalizing" | "processing" | "failed" | "draft" | "review";

export function phaseOf(w: E, dict: Dict, stopping: boolean): Phase {
  if (w.gen.status === "processing") return "processing";
  if (w.gen.status === "failed") return "failed";
  if (dict.status === "loading") return "loading";
  if (dict.status === "listening") return "recording";
  if (stopping && dict.partial) return "finalizing";
  if (w.note) return w.openCount ? "review" : "draft";
  return w.transcript.trim() ? "paused" : "ready";
}
export const PHASE_TEXT: Record<Phase, string> = { ready: "Ready", loading: "Loading speech", recording: "Recording", paused: "Paused", finalizing: "Finalizing", processing: "Processing",
  failed: "Failed", draft: "Draft ready", review: "Awaiting review" };

export function Dictation({ w, dict, phase, onStop, onStart, onFinish, recSecs }: { w: E; dict: Dict; phase: Phase; onStop: () => void; onStart: () => void; onFinish: () => void; recSecs: number }) {
  const [confirm, setConfirm] = useState(false);
  const busy = phase === "processing";
  const listening = dict.status === "listening";
  if (!w.open || !w.provider) return null;
  const run = () => { if (w.note && w.edits > 0 && !confirm) { setConfirm(true); return; } setConfirm(false); if (listening) onFinish(); else w.structure(); };
  return (
    <section className="card" aria-label="Dictation" data-testid="dictation" data-phase={phase}>
      <div className="row between"><h2>Dictation</h2>
        <span className="rec-state" role="status" aria-live="polite"><span className={"dot" + (phase === "recording" ? " live" : "")} /> <span data-testid="phase">{PHASE_TEXT[phase]}</span>{phase === "recording" && ` ${mmss(recSecs)}`}</span></div>
      <div className="row" style={{ margin: "8px 0" }}>
        <button className={listening ? "rec" : "primary"} onClick={listening ? onStop : onStart} disabled={busy || dict.status === "loading"} data-testid="dict-toggle">
          {listening ? "Stop dictation" : dict.status === "loading" ? `Loading speech ${dict.progress}%` : w.transcript.trim() ? "Resume dictation" : "Start dictation"}</button>
        <button className={w.note ? "" : "primary"} style={{ flex: 1 }} onClick={run} disabled={!w.transcript.trim() || busy || w.sign.status === "submitting"} data-testid="structure">
          {busy ? "Structuring…" : w.note ? "Re-structure" : "Finish: structure note"}</button>
      </div>
      {confirm && <div className="banner2 warn" role="alertdialog" aria-label="Replace corrections?"><span>Re-structuring makes a new draft and <b>replaces your {w.edits} correction{w.edits > 1 ? "s" : ""}</b>. Confirmations are cleared too.</span>
        <button className="primary" onClick={run} data-testid="confirm-restructure">Replace draft</button><button onClick={() => setConfirm(false)}>Keep my draft</button></div>}
      {w.gen.status === "failed" && <div className="banner2 bad" role="alert" data-testid="gen-failed"><span><b>The draft could not be made.</b> {w.gen.error} Your dictation is kept; nothing was saved.</span>
        {w.gen.retryable !== false && <button className="primary" onClick={w.structure}>Try again</button>}</div>}
      {dict.status === "error" && <p className="bad" role="alert">Dictation stopped: {dict.error || "microphone not available"}. Start again, or type below.</p>}
      {dict.status === "loading" && <p className="muted">First use downloads the speech model (about 80 MB), then it is cached. Audio is kept while it loads.</p>}
      <label htmlFor="tx" className="sr">Dictation text</label>
      <textarea id="tx" className="tx" value={w.transcript} disabled={busy} onChange={(e) => w.setText(e.target.value)}
        placeholder="Speak naturally, e.g. Lids OU normal. Lens OS 2+ NS. Macula OD drusen. Assessment: cataract OS. Plan: continue latanoprost OU qHS, return 6 months." />
      {dict.partial && <p className="partial" aria-live="off">{dict.partial}</p>}
      <p className="muted" style={{ margin: "4px 0 0" }}>Speech is transcribed on this device; only de-identified text goes to the structuring service.</p>
    </section>
  );
}
