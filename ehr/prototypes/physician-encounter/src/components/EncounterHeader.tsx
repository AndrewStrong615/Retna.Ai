import { patientOf } from "../selectors";
import { Icon } from "../ui/Icons";
import type { Action } from "../reducer";
import type { State } from "../types";

/** Persistent patient identity: stays above the content at every size, whatever panel or drawer is open. */
export function EncounterHeader({ s, d, isWide, isMid }: { s: State; d: (a: Action) => void; isWide: boolean; isMid: boolean }) {
  const p = patientOf(s).profile;
  return (
    <>
      <div className="synthetic-ribbon" role="note">Synthetic preview. Fictional patient, simulated dictation and signing. Nothing here is saved to a chart.</div>
      <div className="pbar" role="region" aria-label="Patient identity">
        <div className="av" aria-hidden="true">{p.initials}</div>
        <div className="id">
          <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
            <h1>{p.name}</h1><span className="badge demo">Demo patient</span>
          </div>
          <div className="meta">
            <span>{p.age} y, {p.sex}</span><span>DOB {p.dob}</span><span>MRN {p.mrn} (demo)</span><span>{p.reason}</span><span>{p.room}, {p.appointment}</span>
          </div>
        </div>
        {p.allergies === "unknown" ? <span className="allergy unk"><Icon n="alert" size={16} />Allergies not recorded</span>
          : p.allergies === "none-confirmed" ? <span className="badge ok">No known allergies (confirmed)</span>
          : <span className="allergy" aria-label={`Allergy: ${p.allergies.map((a) => a.substance).join(", ")}`}><Icon n="alert" size={16} />Allergy: {p.allergies.map((a) => `${a.substance} (${a.reaction})`).join(", ")}</span>}
        <div className="actions">
          {!isWide && <button className="btn sm" onClick={() => d({ type: "DIALOG", dialog: "context" })}><Icon n="panel" size={16} />Context</button>}
          {!isMid && <button className="btn sm" onClick={() => d({ type: "DIALOG", dialog: "side" })}><Icon n="mic" size={16} />Dictation &amp; imaging</button>}
          <button className="btn" onClick={() => d({ type: "DIALOG", dialog: "chart" })}><Icon n="user" size={16} />Open chart</button>
        </div>
      </div>
    </>
  );
}
