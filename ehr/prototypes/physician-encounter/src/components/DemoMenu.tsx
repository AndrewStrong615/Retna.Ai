import type { Action } from "../reducer";
import type { Scenarios, State } from "../types";

const SCEN: { key: keyof Scenarios; label: string }[] = [
  { key: "missingIntake", label: "Missing technician intake" },
  { key: "genFailure", label: "Draft generation fails once" },
  { key: "staleRevision", label: "Stale draft revision" },
  { key: "noPriorImaging", label: "No prior imaging" },
  { key: "saveFailure", label: "Next save fails" },
  { key: "signRejection", label: "Next signature rejected" },
  { key: "longText", label: "Long names and medication list" },
];

/** Test controls, kept out of the physician's screen. Clicks in here are not counted as physician interactions. */
export function DemoMenu({ s, d, onClear }: { s: State; d: (a: Action) => void; onClear: () => void }) {
  const c = s.counts;
  return (
    <div className="demo-menu" id="demo-menu" role="region" aria-label="Demo menu" data-demo data-testid="demo-menu">
      <b>Demo controls</b><div className="muted small">For testing only. Not part of the physician’s screen.</div>
      <h3>Scenarios</h3>
      {SCEN.map((x) => (
        <label key={x.key}><input type="checkbox" checked={s.scenarios[x.key]} onChange={(e) => d({ type: "SET_SCENARIO", key: x.key, value: e.target.checked })} />{x.label}</label>
      ))}
      <h3>Encounter</h3>
      <div className="row">
        <button className="btn sm" onClick={() => { onClear(); d({ type: "RESET" }); }}>Reset to start</button>
        <button className="btn sm" onClick={() => { onClear(); d({ type: "LOAD_REFERENCE" }); }}>Load reference screen</button>
        <button className="btn sm" onClick={() => d({ type: "SWITCH", patient: s.patient === "mitchell" ? "okafor" : "mitchell" })}>Switch patient</button>
      </div>
      <h3>Physician interactions this encounter</h3>
      <div className="small" data-testid="counts">
        Clicks <b data-testid="n-clicks">{c.clicks}</b> · Keystrokes <b data-testid="n-keys">{c.keys}</b> · Navigation keys <b data-testid="n-nav">{c.nav}</b> · Review decisions <b data-testid="n-decisions">{c.decisions}</b>
      </div>
      <div className="small muted">Counts exclude this menu. Dictation and waiting are simulated and not timed here.</div>
    </div>
  );
}
