import { patientOf } from "../selectors";
import { EyeBadge } from "./common";
import type { Action } from "../reducer";
import { ChangesBar } from "./ChangesBar";
import type { State } from "../types";

/** Technician intake values. A missing intake is shown as UNAVAILABLE, never as a normal or zero value. */
export function MeasurementStrip({ s, d }: { s: State; d: (a: Action) => void }) {
  const m = patientOf(s).measurements;
  const missing = s.scenarios.missingIntake;
  const ro = s.phase === "signed" || s.sign.status === "submitting";
  const na = <span className="unavail">Not recorded</span>;
  const two = (od: string, os: string, unit?: string) => (
    <div className="val">
      <span className="eye"><EyeBadge eye="OD" short />{od}{unit && <span className="unit">{unit}</span>}</span>
      <span className="eye"><EyeBadge eye="OS" short />{os}{unit && <span className="unit">{unit}</span>}</span>
    </div>
  );
  return (
    <section className="strip" aria-label="Technician measurements" data-testid="strip">
      <div className="cell"><div className="lab">Visual acuity</div>{missing ? na : two(m.va.od, m.va.os)}</div>
      <div className="cell"><div className="lab">IOP</div>
        {missing ? (
          <div className="val">
            <label className="eye"><EyeBadge eye="OD" short /><input className="num" id="measure-iop-od" inputMode="numeric" aria-label="IOP OD (mmHg), entered by physician" value={s.manual.iopOd} disabled={ro} onChange={(e) => d({ type: "MANUAL", field: "iopOd", value: e.target.value })} /></label>
            <label className="eye"><EyeBadge eye="OS" short /><input className="num" aria-label="IOP OS (mmHg), entered by physician" inputMode="numeric" value={s.manual.iopOs} disabled={ro} onChange={(e) => d({ type: "MANUAL", field: "iopOs", value: e.target.value })} /></label>
          </div>
        ) : two(String(m.iop.od), String(m.iop.os), " mmHg")}
      </div>
      <div className="cell"><div className="lab">Pupils</div><div className="val" style={{ fontSize: 14 }}>{missing ? na : m.pupils}</div></div>
      <div className="cell"><div className="lab">Dilation</div><div className="val" style={{ fontSize: 14 }}>{missing ? na : m.dilation}</div></div>
      <div className="cell"><div className="lab">Intake</div>
        <div className="val" style={{ fontSize: 14 }}>
          {missing ? <><span className="badge warn">Missing</span></> : <span className="badge ok">Complete</span>}
        </div>
      </div>
      <div className="src"><span className="muted small">{missing
        ? <button className="btn sm" disabled={ro} onClick={() => d({ type: "NOT_OBTAINED" })}>{s.manual.notObtained ? "Marked not obtained" : "Mark not obtained"}</button>
        : <details><summary style={{ cursor: "pointer", fontWeight: 600, minHeight: 32 }}>Source</summary><span>{m.by}, {m.at}</span></details>}</span></div>
      <ChangesBar s={s} />
      {missing && <div className="srcline">Technician intake was not finished. Enter IOP for both eyes or mark it not obtained. Values you enter are labelled as yours.</div>}
    </section>
  );
}
