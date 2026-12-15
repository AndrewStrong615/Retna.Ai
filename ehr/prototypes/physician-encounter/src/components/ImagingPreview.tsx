import { patientOf } from "../selectors";
import { Dialog } from "../ui/Dialog";
import { EyeBadge, fmtDate } from "./common";
import type { Action } from "../reducer";
import type { Eye, ImagingStudy, State } from "../types";

/** Clearly illustrative drawing. `cup` only sets the size of the pale circle: this is NOT a measurement or a finding. */
export function Illustration({ study, label }: { study: ImagingStudy; label: string }) {
  const r = 14 + study.cup * 22;
  return (
    <svg viewBox="0 0 160 120" role="img" aria-label={label}>
      <rect width="160" height="120" fill="#14181d" />
      <circle cx="80" cy="60" r="52" fill="#7a2e1e" /><circle cx="80" cy="60" r="52" fill="none" stroke="#a54a30" strokeWidth="3" />
      <circle cx={study.eye === "OD" ? 88 : 72} cy="60" r="20" fill="#e9b97a" /><circle cx={study.eye === "OD" ? 88 : 72} cy="60" r={r * 0.55} fill="#f7e3b8" />
      <path d="M80 60 C 60 40, 40 36, 30 30 M80 60 C 100 80, 120 84, 132 92" stroke="#c76a4a" strokeWidth="2" fill="none" />
      <text x="6" y="14" fill="#fff" fontSize="9" fontFamily="sans-serif">ILLUSTRATION</text>
    </svg>
  );
}

const studiesOf = (s: State, eye: Eye) => patientOf(s).studies.filter((x) => x.eye === eye);
const current = (s: State, eye: Eye) => studiesOf(s, eye).find((x) => x.date === "2026-12-15");
/** Only dated studies from before today count as priors. Undated ones are never treated as proven priors. */
const priors = (s: State, eye: Eye) => (s.scenarios.noPriorImaging ? [] : studiesOf(s, eye).filter((x) => x.date && x.date < "2026-12-15").sort((a, b) => (b.date! > a.date! ? 1 : -1)));
const undated = (s: State, eye: Eye) => (s.scenarios.noPriorImaging ? [] : studiesOf(s, eye).filter((x) => !x.date));

export function ImagingPreview({ s, d }: { s: State; d: (a: Action) => void }) {
  return (
    <section className="panel" aria-label="Imaging" data-testid="imaging">
      <div className="hd"><h2>Imaging</h2><span className="badge sim">Illustrative</span></div>
      <div className="bd">
        <div className="thumbs">
          {(["OD", "OS"] as Eye[]).map((eye) => {
            const c = current(s, eye);
            return (
              <figure key={eye} className="thumb" style={{ margin: 0 }}>
                {c ? <Illustration study={c} label={`${eye} study, ${fmtDate(c.date)}, illustrative drawing`} /> : <div className="muted small" style={{ padding: 20 }}>No study today</div>}
                <figcaption className="cap"><EyeBadge eye={eye} short /> {c ? `${fmtDate(c.date)} · Current` : "No current study"}<br /><span className="muted">{c?.label ?? "—"}</span></figcaption>
              </figure>
            );
          })}
        </div>
        <button className="btn" style={{ marginTop: 10, width: "100%" }} onClick={() => d({ type: "DIALOG", dialog: "imaging" })}>Compare with prior</button>
        {s.scenarios.noPriorImaging && <p className="small muted" style={{ margin: "6px 0 0" }}>No prior imaging on file.</p>}
      </div>
    </section>
  );
}

export function ImagingViewer({ s, d }: { s: State; d: (a: Action) => void }) {
  const im = s.imaging, eye = im.eye;
  const ps = priors(s, eye);
  const prior = ps.find((x) => x.id === im.priorId) ?? ps[0];
  const cur = current(s, eye);
  const other = eye === "OD" ? "OS" : "OD";
  const otherCur = current(s, other);
  const left = prior;
  const right = im.crossEye ? otherCur : cur;
  const Pane = ({ st, role }: { st: ImagingStudy | undefined; role: string }) => (
    <div className="pane" aria-label={role}>
      {st ? (<>
        <Illustration study={st} label={`${st.eye} ${fmtDate(st.date)} ${role}, illustrative drawing`} />
        <div style={{ marginTop: 6 }}><EyeBadge eye={st.eye} /> <b>{fmtDate(st.date)}</b> <span className="badge demo">{role}</span><br /><span className="small muted">{st.label}</span></div>
      </>) : <p className="muted">{role === "Prior" ? `No prior ${eye} study on file. Nothing to compare.` : "No study."}</p>}
    </div>
  );
  return (
    <Dialog title="Compare imaging" onClose={() => d({ type: "DIALOG", dialog: null })} testId="imaging-viewer"
      footer={<><span className="small muted" style={{ marginRight: "auto", alignSelf: "center" }}>Illustrative drawings only. No findings are inferred or interpreted.</span><button className="btn" onClick={() => d({ type: "DIALOG", dialog: null })}>Close</button></>}>
      <div className="viewer">
        <div className="ctrl">
          <fieldset style={{ border: 0, padding: 0, margin: 0, display: "flex", gap: 10, alignItems: "center" }}>
            <legend className="sr-only">Eye</legend>
            {(["OD", "OS"] as Eye[]).map((e) => (
              <label key={e} style={{ display: "inline-flex", gap: 6, alignItems: "center", minHeight: 44 }}>
                <input type="radio" name="eye" checked={eye === e} onChange={() => d({ type: "IMAGING", patch: { eye: e, priorId: null } })} data-autofocus={e === eye ? "" : undefined} />
                <EyeBadge eye={e} />
              </label>
            ))}
          </fieldset>
          <fieldset style={{ border: 0, padding: 0, margin: 0, display: "flex", gap: 4 }} className="seg-ctl">
            <legend className="sr-only">View</legend>
            {(["side", "blink"] as const).map((m) => (
              <label key={m} className={"segopt" + ((im.mode ?? "side") === m ? " on" : "")}>
                <input type="radio" name="vmode" className="sr-only" checked={(im.mode ?? "side") === m} onChange={() => d({ type: "IMAGING", patch: { mode: m } })} />
                {m === "side" ? "Side by side" : "Blink"}
              </label>
            ))}
          </fieldset>
          <label style={{ display: "inline-flex", gap: 6, alignItems: "center", minHeight: 44 }}>
            <input type="checkbox" checked={im.crossEye} onChange={(e) => d({ type: "IMAGING", patch: { crossEye: e.target.checked } })} />
            Compare {eye} with {other} (different eyes)
          </label>
        </div>
        {im.crossEye && <div className="banner warn" style={{ margin: "0 0 12px" }} role="status">Cross-eye comparison: these are different eyes, not a change over time.</div>}
        {!im.crossEye && ps.length === 0 && <div className="banner warn" style={{ margin: "0 0 12px" }} role="status">No dated prior {eye} study is on file{undated(s, eye).length ? ` (${undated(s, eye).length} undated study is not treated as a prior)` : ""}. Showing today’s study only.</div>}
        {!im.crossEye && ps.length > 0 && undated(s, eye).length > 0 && <p className="small muted" style={{ marginTop: 0 }}>{undated(s, eye).length} undated {eye} study not used as a prior.</p>}
        {!im.crossEye && ps.length > 0 && (
          <fieldset className="timeline" style={{ border: 0, padding: 0, margin: "0 0 12px" }}>
            <legend className="small muted">Compare today with an earlier {eye} study</legend>
            {ps.map((x) => (
              <label key={x.id} className={"tl" + (prior?.id === x.id ? " on" : "")}>
                <input type="radio" name="prior" className="sr-only" checked={prior?.id === x.id} onChange={() => d({ type: "IMAGING", patch: { priorId: x.id } })} />
                <span className="thumb" aria-hidden="true"><Illustration study={x} label="" /></span>
                <b>{fmtDate(x.date)}</b><span className="small muted">{x.label}</span>
              </label>
            ))}
            <span className="tl now"><span className="thumb" aria-hidden="true">{cur && <Illustration study={cur} label="" />}</span><b>{cur ? fmtDate(cur.date) : "Today"}</b><span className="badge ok">Current</span></span>
          </fieldset>
        )}
        {(im.mode ?? "side") === "blink" && !im.crossEye && left ? (
          <div className="panels one">
            <Pane st={im.blinkShowPrior ? left : right} role={im.blinkShowPrior ? "Prior" : "Current"} />
            <button className="btn" onClick={() => d({ type: "IMAGING", patch: { blinkShowPrior: !im.blinkShowPrior } })} aria-pressed={!!im.blinkShowPrior}>Show {im.blinkShowPrior ? "current" : "prior"}</button>
            <div role="status" className="sr-only">{im.blinkShowPrior ? "Showing prior study" : "Showing current study"}</div>
          </div>
        ) : (
          <div className="panels">
            {im.crossEye ? <Pane st={cur} role={`${eye} current`} /> : <Pane st={left} role="Prior" />}
            <Pane st={right} role={im.crossEye ? `${other} current` : "Current"} />
          </div>
        )}
      </div>
    </Dialog>
  );
}
