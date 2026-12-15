import { useEffect, useState } from "react";
import { pendingSegments, scriptComplete, transcriptParts } from "../selectors";
import { Icon } from "../ui/Icons";
import { mmss } from "./common";
import type { Action } from "../reducer";
import type { State } from "../types";

/** Waveform bars are a pure function of the simulated clock: no microphone, no random numbers. */
function Wave({ s }: { s: State }) {
  const active = s.phase === "dictating";
  return (
    <svg className="wave" viewBox="0 0 200 44" role="img" aria-label={active ? "Simulated waveform, recording" : "Simulated waveform, idle"}>
      {Array.from({ length: 50 }, (_, i) => {
        const h = active ? 5 + 16 * Math.abs(Math.sin(i * 0.9 + s.wall * 1.7) * Math.cos(i * 0.31 + s.wall * 0.6)) : 3;
        return <rect key={i} x={i * 4 + 1} y={22 - h} width="2.4" height={h * 2} rx="1.2" fill={active ? "#0f766e" : "#9db2bd"} />;
      })}
    </svg>
  );
}

export function DictationControls({ s, d }: { s: State; d: (a: Action) => void }) {
  const parts = transcriptParts(s);
  const pending = pendingSegments(s);
  const complete = scriptComplete(s) && s.phase !== "dictating" && s.phase !== "paused";
  const [replay, setReplay] = useState<number | null>(null);
  useEffect(() => {
    if (replay === null) return;
    if (replay >= parts.length) { const t = setTimeout(() => setReplay(null), 600); return () => clearTimeout(t); }
    const t = setTimeout(() => setReplay(replay + 1), 900);
    return () => clearTimeout(t);
  }, [replay, parts.length]);

  const primary = s.phase === "dictating"
    ? <button id="dictation" className="btn primary" onClick={() => d({ type: "DICTATE_PAUSE" })}><Icon n="pause" />Pause</button>
    : s.phase === "paused"
      ? <button id="dictation" className="btn primary" onClick={() => d({ type: "DICTATE_START" })}><Icon n="mic" />Resume</button>
      : <button id="dictation" className="btn primary" onClick={() => d({ type: "DICTATE_START" })} disabled={s.phase === "finalizing" || s.phase === "signed" || complete}><Icon n="mic" />{complete ? "Dictation finished" : "Start dictation"}</button>;
  const status = s.phase === "dictating" ? "Recording (simulated)" : s.phase === "paused" ? "Paused" : s.phase === "finalizing"
    ? (s.gen.status === "running" ? "Creating the draft…" : s.gen.status === "failed" ? "Draft creation failed" : `Finalizing ${pending} last ${pending === 1 ? "segment" : "segments"}…`)
    : s.phase === "drafted" ? "Draft ready" : s.phase === "signed" ? "Signed (simulated)" : "Ready to dictate";
  const shown = parts.slice(-3);
  return (
    <section className="panel" aria-label="Dictation" data-testid="dictation">
      <div className="hd"><h2>Dictation</h2><span className="badge sim">Simulated · no microphone</span></div>
      <div className="bd">
        <div className="rec">
          {primary}
          <button className="btn" onClick={() => d({ type: "DICTATE_FINISH" })} disabled={s.phase !== "dictating" && s.phase !== "paused"}><Icon n="stop" />Finish</button>
          <span className="timer" aria-label={`Elapsed ${mmss(s.elapsed)}`}>{mmss(s.elapsed)}</span>
        </div>
        <Wave s={s} />
        <div className="status" role="status" data-testid="dict-status">{status}</div>
        {s.gen.status === "failed" && (
          <div className="banner bad" style={{ margin: "8px 0 0" }} role="alert">
            <span className="grow">{s.gen.error}</span>
            {s.gen.kind === "failed" && <button id="gen-retry" className="btn sm" onClick={() => d({ type: "GEN_RETRY" })}>Retry</button>}
            {s.gen.kind === "unsupported" && <button className="btn sm" onClick={() => d({ type: "SET_TAB", tab: "transcript" })}>Open transcript</button>}
          </div>
        )}
        <div className="excerpt" style={{ marginTop: 10 }} role="group" aria-label="Transcript excerpt">
          {parts.length === 0 ? <span className="muted">The transcript appears here as you dictate.</span> : shown.map((p) => (
            <div key={p.id} className={"seg" + (p.final ? "" : " prov") + (replay === p.id ? " play" : "")}>
              <span className="segtag">{p.final ? "Final" : "Provisional"}</span>{p.text}
            </div>
          ))}
        </div>
        <div style={{ marginTop: 8, display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <button className="btn sm" disabled={parts.length === 0 || s.phase === "dictating"} onClick={() => setReplay(replay === null ? 0 : null)} aria-pressed={replay !== null}>
            <Icon n={replay === null ? "play" : "stop"} size={14} />{replay === null ? "Replay transcript" : "Stop replay"}
          </button>
          <span className="small muted">Text replay only, no audio.</span>
        </div>
      </div>
    </section>
  );
}
