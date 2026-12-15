import { patientOf } from "../selectors";
import { Dialog } from "../ui/Dialog";
import { EyeBadge, fmtDate } from "./common";
import type { Action } from "../reducer";
import type { State } from "../types";

/** "Open chart": prior findings and technician values, without leaving (or losing) the draft. */
export function ChartDrawer({ s, d }: { s: State; d: (a: Action) => void }) {
  const f = patientOf(s);
  const p = f.profile, m = f.measurements;
  return (
    <Dialog sheet title="Patient chart" onClose={() => d({ type: "DIALOG", dialog: null })} testId="chart-drawer"
      footer={<button className="btn primary" onClick={() => d({ type: "DIALOG", dialog: null })}>Back to note</button>}>
      <div className="sec"><h3>Identity</h3><div>{p.name} <span className="badge demo">Demo patient</span></div><div className="muted small">{p.age} y, {p.sex} · DOB {p.dob} · MRN {p.mrn} (demo)</div></div>
      <div className="sec"><h3>Allergies</h3>
        {p.allergies === "unknown" ? <span className="badge warn">Unavailable: allergies were not recorded</span>
          : p.allergies === "none-confirmed" ? <span className="badge ok">None known (confirmed)</span>
          : <ul>{p.allergies.map((a) => <li key={a.substance}><b>{a.substance}</b>, {a.reaction} <span className="badge ok">Confirmed</span></li>)}</ul>}
      </div>
      <div className="sec"><h3>Technician values today</h3>
        {s.scenarios.missingIntake ? <span className="badge warn">Unavailable: intake not finished</span> : <>
          <div>VA <EyeBadge eye="OD" short /> {m.va.od} <EyeBadge eye="OS" short /> {m.va.os}</div>
          <div>IOP <EyeBadge eye="OD" short /> {m.iop.od} <EyeBadge eye="OS" short /> {m.iop.os} mmHg</div>
          <div className="muted small">{m.by}, {m.at}. {m.pupils}. {m.dilation}.</div></>}
      </div>
      <div className="sec"><h3>Previous visit</h3><div>{fmtDate(p.lastVisit.date)} · {p.lastVisit.by}</div><div>{p.lastVisit.summary}</div></div>
      <div className="sec"><h3>Problems</h3><ul>{p.problems.map((x) => <li key={x.text}>{x.text} <span className="muted small">since {x.since}</span></li>)}</ul></div>
      <div className="sec"><h3>Medications</h3><ul>{p.medications.map((x) => <li key={x.name}>{x.name}<span className="sub">{x.sig} · {x.source}</span></li>)}</ul></div>
      <div className="sec"><h3>Not on file (unavailable, not confirmed absent)</h3><ul>{p.notOnFile.map((x) => <li key={x}>{x}</li>)}</ul></div>
      <div className="sec"><h3>Confirmed absent</h3><ul>{p.confirmedAbsent.map((x) => <li key={x}>{x}</li>)}</ul></div>
    </Dialog>
  );
}
