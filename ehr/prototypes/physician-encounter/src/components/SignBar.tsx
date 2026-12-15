import { blockers, reviewCount } from "../selectors";
import { Icon } from "../ui/Icons";
import { Dialog } from "../ui/Dialog";
import { patientOf } from "../selectors";
import type { Action } from "../reducer";
import type { State } from "../types";

export function focusId(id?: string) {
  if (!id) return;
  const el = document.getElementById(id);
  if (el) { el.scrollIntoView({ block: "center" }); (el as HTMLElement).focus({ preventScroll: true }); }
}

/** Sticky footer: save state, actionable review count, the visible blocking reason, Save & exit, Review & sign. */
export function SignBar({ s, d }: { s: State; d: (a: Action) => void }) {
  const bl = blockers(s);
  const n = reviewCount(s);
  const first = bl[0];
  const signed = s.phase === "signed";
  const saveText = signed ? (s.save.status === "failed" ? "Signed record not stored" : "Signed record stored") : s.save.status === "saving" ? "Saving…" : s.save.status === "failed" ? "Save failed" : s.save.status === "dirty" ? "Unsaved changes" : s.save.at ? `Saved ${s.save.at}` : "Nothing to save";
  return (
    <footer className="footer" aria-label="Encounter actions" data-testid="footer">
      <div className="state" data-testid="save-state">
        <Icon n={s.save.status === "failed" ? "alert" : "save"} size={16} /><span role="status">{saveText}</span>
        {s.save.status === "failed" && !signed && <button id="save-retry" className="link" onClick={() => d({ type: "SAVE_START" })}>Retry</button>}
      </div>
      <button className={"count" + (n === 0 ? " zero" : "")} disabled={n === 0} onClick={() => focusId(bl.find((b) => b.id.startsWith("review") || b.id === "assessment")?.focus)} data-testid="review-count">
        {n === 0 ? "Nothing to review" : `${n} to review`}
      </button>
      <div id="sign-reason" className={"reason" + (bl.length === 0 ? " clear" : "")} data-testid="reason" role="status">
        {signed ? "Signed (simulated). Record is read-only." : first ? <><Icon n="alert" size={16} />{first.text}{bl.length > 1 && <span className="muted small">&nbsp;+{bl.length - 1} more</span>}</> : <><Icon n="check" size={16} />Ready to review and sign.</>}
      </div>
      <div className="actions">
        <button className="btn" disabled={signed || s.save.status === "saving" || !!s.sync.conflict} onClick={() => d({ type: "SAVE_START", exit: true })}>Save &amp; exit</button>
        <button className="btn primary" aria-disabled={bl.length > 0 || signed} aria-describedby="sign-reason" disabled={signed}
          onClick={() => (bl.length ? focusId(first.focus) : d({ type: "DIALOG", dialog: "sign" }))}>
          <Icon n="shield" size={16} />Review &amp; sign
        </button>
      </div>
    </footer>
  );
}

export function SignDialog({ s, d }: { s: State; d: (a: Action) => void }) {
  const p = patientOf(s).profile;
  const dr = s.draft!;
  const edits = dr.history.filter((h) => h.by === "physician" && h.kind === "edit").length;
  const busy = s.sign.status === "submitting";
  return (
    <Dialog title="Review & sign" onClose={() => d({ type: "DIALOG", dialog: null })} testId="sign-dialog"
      footer={<>
        <button className="btn" onClick={() => d({ type: "DIALOG", dialog: null })}>Cancel</button>
        {s.sign.status === "stale" && <button className="btn" onClick={() => d({ type: "REFRESH_REVISION" })}>Refresh revision (keeps edits)</button>}
        <button className="btn primary" disabled={busy || s.sign.status === "stale"} aria-busy={busy} onClick={() => d({ type: "SIGN_SUBMIT" })} data-autofocus>
          {busy ? "Signing…" : "Simulate signature"}
        </button>
      </>}>
      <p style={{ marginTop: 0 }}><b>{p.name}</b> <span className="badge demo">Demo patient</span></p>
      <p>This is a <b>simulated</b> signature. No real chart, signature or billing is touched.</p>
      <ul>
        <li>Draft revision {dr.revision}, {Object.values(dr.fields).filter((f) => f.value !== null).length} documented entries</li>
        <li>Review decisions made by you: {s.counts.decisions}</li>
        <li>Fields you edited: {edits}</li>
      </ul>
      {(s.sign.status === "rejected" || s.sign.status === "stale" || s.sign.status === "storage") && <div className="banner bad" style={{ margin: 0 }} role="alert">{s.sign.error}</div>}
    </Dialog>
  );
}
