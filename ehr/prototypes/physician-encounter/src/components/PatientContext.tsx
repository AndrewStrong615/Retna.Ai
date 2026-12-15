import { patientOf } from "../selectors";
import { EyeBadge, fmtDate } from "./common";
import { PressureTrend } from "./PressureTrend";
import type { State } from "../types";

/** Left column: only what the visit needs. Last visit, active problems, medications, pressure trend. */
export function PatientContext({ s }: { s: State }) {
  const p = patientOf(s).profile;
  return (
    <div className="stack" data-testid="context">
      <section className="panel" aria-labelledby="ctx-last"><div className="hd"><h2 id="ctx-last">Last visit</h2></div><div className="bd">
        <div style={{ fontWeight: 600 }}>{fmtDate(p.lastVisit.date)} · {p.lastVisit.by}</div>
        <p style={{ margin: "4px 0" }}>{p.lastVisit.summary}</p>
        <div className="small muted">IOP then: <EyeBadge eye="OD" short /> {p.lastVisit.iop.od} <EyeBadge eye="OS" short /> {p.lastVisit.iop.os} mmHg</div>
      </div></section>
      <section className="panel" aria-labelledby="ctx-prob"><div className="hd"><h2 id="ctx-prob">Active problems</h2></div><div className="bd"><div className="sec"><ul>
        {p.problems.map((x) => <li key={x.text}>{x.text} {x.eye && <EyeBadge eye={x.eye} short />}<span className="sub">since {x.since}</span></li>)}
      </ul></div></div></section>
      <section className="panel" aria-labelledby="ctx-med"><div className="hd"><h2 id="ctx-med">Medications</h2><span className="muted small">{p.medications.length}</span></div><div className="bd"><div className="sec"><ul>
        {p.medications.map((m) => <li key={m.name}>{m.name} {m.eye && <EyeBadge eye={m.eye} short />}<span className="sub">{m.sig} · {m.source}</span></li>)}
      </ul></div></div></section>
      <section className="panel" aria-labelledby="ctx-iop"><div className="hd"><h2 id="ctx-iop">Pressure trend</h2></div><div className="bd"><PressureTrend s={s} /></div></section>
    </div>
  );
}
