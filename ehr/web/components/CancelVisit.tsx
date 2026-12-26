"use client";
// A visit opened by mistake (wrong patient, duplicate, nobody seen) is cancelled here, with a reason: two clicks, no typing.
// What the visit already holds is named by the server and must be seen before it goes through; nothing is erased.
import { useState } from "react";
import { api, errText, go } from "@/lib/api";
import { Modal } from "@/components/encounter/Modal";
import { leaveAnyway } from "@/lib/keys";
import { unsaved as unsavedReads } from "@/components/ScanReads";

const REASONS = ["Opened by mistake", "Wrong patient", "Duplicate visit", "Patient was not seen"];
export const CLOSED = ["signed", "billed", "cancelled"];

/** `onClose`: opened from a menu, in a window of its own (`shown`); without it, its own button under the visit. */
export function CancelVisit({ id, unsaved, busy, shown, onClose }: { id: string; unsaved: boolean; busy: boolean; shown?: boolean; onClose?: () => void }) {
  const [mine, setOpen] = useState(false), open = onClose ? !!shown : mine, close = () => { setOpen(false); onClose?.(); setHas([]); setErr(""); }, [reason, setReason] = useState(""), [other, setOther] = useState(false);
  const [has, setHas] = useState<string[]>([]), [err, setErr] = useState(""), [sending, setSending] = useState(false);
  const cancel = async () => {
    setSending(true); setErr("");
    try { await api(`/encounters/${id}/cancel`, { body: { reason: reason.trim(), seen: has } }); leaveAnyway(); go("/worklist"); }
    catch (x: any) { setSending(false); if (x.detail?.code === "has_content") setHas(x.detail.has); else setErr(errText(x)); }
  };
  if (!open) return onClose ? null : <p className="muted small"><button className="link" onClick={() => setOpen(true)} disabled={busy} data-testid="cancel-open">Opened by mistake? Cancel this visit</button></p>;
  const form = (
    <section className={onClose ? undefined : "card"} aria-label="Cancel this visit" data-testid="cancel-visit">
      <h2>Cancel this visit</h2>
      <p className="muted">It leaves every list and cannot be reopened, signed or billed. Whatever was entered stays on record, marked cancelled; images stay with the patient. If it came from a booking, the front desk gets the booking back.</p>
      <div className="row" role="group" aria-label="Reason">
        {REASONS.map((r) => <button key={r} aria-pressed={!other && reason === r} className={!other && reason === r ? "primary" : ""} disabled={sending} onClick={() => { setOther(false); setReason(r); }}>{r}</button>)}
        <button aria-pressed={other} className={other ? "primary" : ""} disabled={sending} onClick={() => { setOther(true); setReason(""); }}>Other</button>
      </div>
      {other && <input style={{ width: "100%", marginTop: 8 }} autoFocus maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Why is it cancelled?" aria-label="Reason for cancelling" />}
      {has.length > 0 && <p className="warn" role="alert" data-testid="cancel-has"><b>This visit already has {has.join(", ")}.</b> If the patient was seen, finish and sign it instead.</p>}
      {!other && reason === "Wrong patient" && <p className="warn"><b>Check this patient&apos;s chart too.</b> Allergies, medications, problems and images added today belong to the patient, not the visit, so they are not undone.</p>}
      {(unsaved || unsavedReads()) && <p className="warn">What is on this screen and not saved will be lost.</p>}
      {err && <p className="bad" role="alert">{err}</p>}
      <div className="row" style={{ marginTop: 10 }}>
        <button className="primary" onClick={cancel} disabled={busy || sending || reason.trim().length < 3} data-testid="cancel-confirm">{sending ? "Cancelling…" : has.length ? "Cancel it anyway" : "Cancel visit"}</button>
        <button onClick={close} disabled={sending}>Keep the visit</button></div>
    </section>);
  return onClose ? <Modal label="Cancel this visit" narrow onClose={() => { if (!sending) close(); }}>{form}</Modal> : form;
}

// Shown in place of the signed note.
export function CancelledView({ enc }: { enc: any }) {
  const draft = [...(enc.notes ?? [])].reverse().find((n: any) => n.kind === "ai_draft");
  return (
    <section className="card" aria-label="Cancelled visit" data-testid="cancelled-visit">
      <h2>Visit cancelled</h2>
      <p><b>{enc.cancel_reason}</b> <span className="muted">· {enc.cancelled_by_name ?? "a physician"}, {new Date(enc.cancelled_at).toLocaleString()}</span></p>
      <p className="muted">Nothing here was signed, and nothing can be added. To see this patient, start a new visit.</p>
      {(enc.prescriptions ?? []).map((r: any) => <p key={r.rx_id} className="warn">A {r.kind} prescription was written here. It is not valid.</p>)}
      {draft?.transcript && <details><summary className="muted">Dictation of the draft that was never signed</summary><pre style={{ whiteSpace: "pre-wrap" }}>{draft.transcript}</pre></details>}
    </section>);
}
