"use client";
// Persistent action bar. It says what is unsaved, what blocks signing and why, and never shows a save or a signature
// that the server has not confirmed. "Save & exit" exists but is disabled with its reason until the server can keep a
// physician's draft (the workspace detects this); it must never look like it saved something it did not.
import { useState } from "react";
import { Modal } from "./Modal";
import type { useEncounter } from "@/lib/encounter/useEncounter";

type E = ReturnType<typeof useEncounter>;

export function reasonBlocked(w: E): string | null {
  if (!w.provider) return "Only the provider can sign.";
  if (!w.note) return "Dictate and press Finish to make a draft to review.";
  if (w.gen.status === "processing") return "A draft is being made.";
  if (w.sign.status === "stale") return "A newer draft exists. Load it first.";
  if (w.conflict) return "A newer saved version exists. Choose which to keep.";
  if (w.checking) return "Checking your latest edit with the server…";
  if (w.status === "failed" || w.status === "saving" || w.status === "modified") if (w.mode === "on") return w.status === "failed" ? "Your edits could not be saved. Retry the save." : "Saving your latest edit…";
  if (w.openCount) return `${w.openCount} item${w.openCount > 1 ? "s" : ""} to resolve before signing.`;
  return null;
}

export function SaveState({ w }: { w: E }) {
  if (w.mode !== "on") return w.dirty ? <b className="warn" data-testid="unsaved">Not saved on the server: your edits stay on this screen until you sign.</b> : <span className="muted" data-testid="save-state">No unsaved edits.</span>;
  if (!w.note) return <span className="muted" data-testid="save-state">Nothing to save yet.</span>;
  const t = w.savedAt ? new Date(w.savedAt).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : "";
  if (w.status === "none") return <span data-testid="save-state" data-s="none" role="status">Not saved yet</span>;
  if (w.status === "saving") return <span data-testid="save-state" data-s="saving" role="status">Saving…</span>;
  if (w.status === "modified") return <b className="warn" data-testid="save-state" data-s="modified" role="status">Unsaved changes</b>;
  if (w.status === "failed") return <b className="bad" data-testid="save-state" data-s="failed" role="alert">Not saved. {w.syncError?.message} {w.syncError?.retryable && <button onClick={w.retrySave} data-testid="retry-save">Retry now</button>}</b>;
  if (w.status === "conflict") return <b className="warn" data-testid="save-state" data-s="conflict">Not saved: a newer version exists</b>;
  return <span className="ok" data-testid="save-state" data-s="saved" role="status">Saved{t ? ` at ${t}` : ""}</span>;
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
            <SaveState w={w} />
            {" "}{blocked && <span data-testid="blocked-reason">{blocked}</span>}
            {!blocked && w.note && <span className="ok" data-testid="ready">Ready to sign.</span>}
          </>}
      </div>
      {!signed && <>
        <button disabled={w.mode !== "on" || !w.note || !!w.conflict || submitting || !w.provider} onClick={() => w.saveAndExit()} data-testid="save-exit"
          title={w.mode === "on" ? "" : "The server cannot keep a draft yet. Sign, or leave and unsaved edits are lost (you will be asked)."}>{w.status === "saving" ? "Saving…" : "Save & exit"}</button>
        <button className="primary" disabled={!!blocked || submitting} onClick={() => setDlg(true)} data-testid="review-sign">{submitting ? "Signing…" : "Review & sign"}</button>
      </>}
      {signed && w.next && <button className="primary" onClick={onOpenNext}>Open next patient</button>}
      {dlg && w.note && (
        <Modal label="Review and sign" onClose={() => setDlg(false)} testId="sign-dialog" narrow>
          <h2>Sign this note?</h2>
          <p><b>Assessment:</b> {w.note.findings.assessment_text}</p>
          {w.note.findings.plan_text && <p><b>Plan:</b> {w.note.findings.plan_text}</p>}
          <p className="muted">{w.rows.filter((r) => r.state === "confirmed").length} flagged item(s) confirmed by you · {w.edits} correction{w.edits === 1 ? "" : "s"}. The server checks the note again; if anything is still open it will refuse and tell you.</p>
          <div className="row" style={{ justifyContent: "flex-end" }}>
            <button onClick={() => setDlg(false)}>Back to note</button>
            <button className="primary" data-autofocus disabled={submitting} onClick={() => { setDlg(false); w.doSign(); }} data-testid="confirm-sign">Sign</button></div>
        </Modal>)}
    </div>
  );
}
