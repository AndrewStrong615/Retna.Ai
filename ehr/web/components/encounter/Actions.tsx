"use client";
// Persistent action bar. It says what is unsaved, what blocks signing and why, and never shows a save or a signature
// that the server has not confirmed. "Save & exit" exists but is disabled with its reason until the server can keep a
// physician's draft (adapter.physicianDraftAvailable); it must never look like it saved something it did not.
import { useState } from "react";
import { Modal } from "./Modal";
import { physicianDraftAvailable } from "@/lib/encounter/adapter";
import type { useEncounter } from "@/lib/encounter/useEncounter";

type E = ReturnType<typeof useEncounter>;

export function reasonBlocked(w: E): string | null {
  if (!w.provider) return "Only the provider can sign.";
  if (!w.note) return "Dictate and press Finish to make a draft to review.";
  if (w.gen.status === "processing") return "A draft is being made.";
  if (w.sign.status === "stale") return "A newer draft exists. Load it first.";
  if (w.openCount) return `${w.openCount} item${w.openCount > 1 ? "s" : ""} to resolve before signing.`;
  return null;
}

export function ActionBar({ w, onOpenNext }: { w: E; onOpenNext: () => void }) {
  const [dlg, setDlg] = useState(false);
  const blocked = reasonBlocked(w), submitting = w.sign.status === "submitting";
  if (!w.enc) return null;
  const signed = !w.open;
  return (
    <div className="actions" role="region" aria-label="Encounter actions" data-testid="actions">
      <div className="why2" aria-live="polite">
        {signed ? <b className="ok" data-testid="action-signed">Signed. This record is read-only.</b>
          : <>
            {w.dirty ? <b className="warn" data-testid="unsaved">Not saved on the server: your edits stay on this screen until you sign.</b> : <span className="muted">No unsaved edits.</span>}
            {" "}{blocked && <span data-testid="blocked-reason">{blocked}</span>}
            {!blocked && w.note && <span className="ok" data-testid="ready">Ready to sign.</span>}
          </>}
      </div>
      {!signed && <>
        <button disabled title={physicianDraftAvailable ? "" : "Saving a draft on the server is not available yet. Sign, or leave and your unsaved edits are lost (you will be asked)."} data-testid="save-exit">Save &amp; exit</button>
        <button className="primary" disabled={!!blocked || submitting} onClick={() => setDlg(true)} data-testid="review-sign">{submitting ? "Signing…" : "Review & sign"}</button>
      </>}
      {signed && w.next && <button className="primary" onClick={onOpenNext}>Open next patient</button>}
      {dlg && w.note && (
        <Modal label="Review and sign" onClose={() => setDlg(false)} testId="sign-dialog" narrow>
          <h2>Sign this note?</h2>
          <p><b>Assessment:</b> {w.note.findings.assessment_text}</p>
          {w.note.findings.plan_text && <p><b>Plan:</b> {w.note.findings.plan_text}</p>}
          <p className="muted">{w.ack.size} item{w.ack.size === 1 ? "" : "s"} confirmed by you · {w.edits} correction{w.edits === 1 ? "" : "s"}. The server checks the note again; if anything is still open it will refuse and tell you.</p>
          <div className="row" style={{ justifyContent: "flex-end" }}>
            <button onClick={() => setDlg(false)}>Back to note</button>
            <button className="primary" data-autofocus disabled={submitting} onClick={() => { setDlg(false); w.doSign(); }} data-testid="confirm-sign">Sign</button></div>
        </Modal>)}
    </div>
  );
}
