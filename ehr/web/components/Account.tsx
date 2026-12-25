"use client";
// What one patient owes the clinic and has paid (backend app/payments.py). A payment is only recorded here: no card is charged.
import { useEffect, useRef, useState } from "react";
import { api, DEMO, errText, link, role } from "@/lib/api";
import { day } from "@/components/Shell";
import { Receipt, usePaper } from "@/components/Paper";
import { TryAgain } from "@/components/TryAgain";

export const usd = (x: any) => `$${Math.abs(Number(x)).toFixed(2)}`;
export const owes = (b: any) => (Number(b) > 0 ? `owes ${usd(b)}` : Number(b) < 0 ? `paid ahead ${usd(b)}` : "nothing owed");

export function Account({ pid, copay }: { pid: string; copay?: any }) {
  const [a, setA] = useState<any>(null);
  const [f, setF] = useState<{ kind: string; amount: string; method: string; note: string; claim?: string } | null>(null);
  const [voiding, setVoiding] = useState<{ id: string; reason: string } | null>(null);
  const [limit, setLimit] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(""), [lost, setLost] = useState("");   // lost: why the account could not be loaded
  const [fresh, setFresh] = useState("");      // the payment that was just saved: its receipt is one press away
  const { print, paper } = usePaper();
  const saveId = useRef("");   // one number per filled-in form: pressing Save again after a lost answer cannot record it twice
  const load = () => api(`/patients/${pid}/account`).then((x) => (setA(x), setLost(""), x)).catch((x) => (setLost(errText(x)), null));
  useEffect(() => void load(), [pid]);
  const start = (kind: string, visit?: any) => {
    saveId.current = crypto.randomUUID(); setErr(""); setVoiding(null); setFresh("");
    const today = a.payments.some((p: any) => day(p.taken_at) === day(new Date().toISOString()));   // today's copay may be in it
    const due = Number(a.balance) > 0 ? a.balance : !Number(a.balance) && !Number(a.waiting) && !today && copay ? copay : "";
    if (kind === "writeoff") api("/clinic/billing-rules").then((r) => setLimit(r.writeoff_limit)).catch(() => {});   // only the hint: the server decides
    setF({ kind, amount: kind === "payment" && due ? Number(due).toFixed(2) : "", method: "card", note: "", ...(visit && { claim: visit.claim_id, amount: Math.min(Number(a.balance), left(visit)).toFixed(2) }) });
  };
  const what = (p: any) => (p.method === "writeoff" ? `${p.kind === "void" ? "write-off taken back" : "written off"} ${usd(p.amount)}` : `${p.kind} ${usd(p.amount)} · ${p.method}`);
  const left = (v: any) => Number(v.share) - Number(v.written_off);
  const startVoid = (id: string) => { saveId.current = crypto.randomUUID(); setErr(""); setF(null); setFresh(""); setVoiding({ id, reason: "" }); };
  const send = async (path: string, body: any) => {
    setBusy(true); setErr("");
    let failed: any = null;
    try { await api(path, { body: { payment_id: saveId.current, ...body } }); } catch (x) { failed = x; }
    // Look again before anyone can start another payment: the old balance would invite recording it twice, and a save whose
    // answer was lost may be on file already.
    const now = await load();
    if (!failed || now?.payments.some((p: any) => p.payment_id === saveId.current)) {
      setF(null); setVoiding(null); if (!now) setA(null);
      if (failed?.status !== 409 && path.endsWith("/payments")) setFresh(saveId.current);
      if (failed?.status === 409) setErr("This form was already saved earlier, with other details. Check what is on file above and void it if it is wrong.");
    }
    else setErr(errText(failed));
    setBusy(false);
  };
  const toSecond = async (v: any) => { setBusy(true); setErr(""); await api(`/claims/${v.claim_id}/second`, { method: "POST" }).catch((x) => setErr(errText(x))); await load(); setBusy(false); };
  const cancel = () => { setF(null); setVoiding(null); setA(null); setErr(""); load(); };   // after a lost answer the old balance may be wrong
  const receipt = async (id: string) => { setBusy(true); setErr(""); await api(`/payments/${id}/receipt`).then((r) => print(<Receipt r={r} />)).catch((x) => setErr(errText(x))); setBusy(false); };
  const biller = ["biller", "admin"].includes(role() ?? "");
  const again = <TryAgain what={a ? "The account below may be out of date." : "The account could not be loaded."} err={lost} again={load} />;
  if (!a) return <>{err && <p className="alert bad" role="alert">{err}</p>}{!lost && <p className="muted">Loading...</p>}{again}</>;
  return (
    <div data-testid="account">{again}{paper}
      <h3>Account <span className={"pill r " + (Number(a.balance) > 0 ? "warn" : "")} data-testid="balance">{owes(a.balance)}</span></h3>
      {Number(a.waiting) > 0 && <p className="muted sm" style={{ margin: "0 0 8px" }} data-testid="waiting">{usd(a.waiting)} is waiting for a second insurer: do not ask the patient for it{Number(a.balance) < 0 && ", and do not refund yet"}.</p>}
      {a.visits.map((v: any) => <div key={v.claim_id} className="kv2"><span>Visit {v.date_of_service}</span><span>{v.self_pay ? "billed to the patient" : Number(v.waiting) > 0 ? `waiting for ${v.second_payer},` : <>patient&apos;s share</>} {usd(Number(v.waiting) || v.share)}
        {v.second_status === "paid" && <span className="muted sm" style={{ display: "block" }}>{v.second_payer} paid {usd(v.second_paid)}</span>}
        {biller && v.could_go_to && <button className="mini" style={{ display: "block" }} disabled={busy || !!f || !!voiding} onClick={() => toSecond(v)}>Send it to {v.could_go_to}</button>}
        {biller && Number(a.balance) > 0 && left(v) > 0 && <button className="mini" style={{ display: "block" }} disabled={busy || !!f || !!voiding} onClick={() => start("writeoff", v)}>Write off</button>}</span></div>)}
      {a.payments.map((p: any) => (
        <div key={p.payment_id} className="kv2"><span>{day(p.taken_at)}</span>
          <span>{p.voided ? <s>{what(p)}</s> : what(p)}{p.voided && " · voided"}{p.lapsed && !p.voided && p.kind === "writeoff" && " · no longer counts: the charge it was for has ended"}
            <span className="muted sm" style={{ display: "block" }}>{p.taken_by_name}{p.note && `: ${p.note}`}</span>
            {!DEMO && ["payment", "refund"].includes(p.kind) && voiding?.id !== p.payment_id && <button className="mini" style={{ marginRight: 6 }} disabled={busy} onClick={() => void receipt(p.payment_id)}>Receipt</button>}
            {!p.voided && p.kind !== "void" && (p.kind !== "writeoff" || biller) && voiding?.id !== p.payment_id && <button className="mini" disabled={busy || !!f || !!voiding} onClick={() => startVoid(p.payment_id)}>Entered by mistake</button>}
            {voiding?.id === p.payment_id && <form onSubmit={(e) => { e.preventDefault(); send(`/payments/${p.payment_id}/void`, { reason: voiding!.reason }); }}>
              <label>What was wrong<input autoFocus required minLength={3} maxLength={300} value={voiding!.reason} onChange={(e) => setVoiding({ ...voiding!, reason: e.target.value })} /></label>
              <div className="row" style={{ marginTop: 6 }}><button className="primary mini" disabled={busy}>Void it</button><button type="button" className="mini" disabled={busy} onClick={cancel}>Keep it</button></div></form>}
          </span></div>))}
      {fresh && !DEMO && <div className="callout" data-testid="saved" role="status">Saved. <button className="mini" disabled={busy} onClick={() => void receipt(fresh)}>Print receipt</button></div>}
      {!f ? <div className="row" style={{ marginTop: 10 }}><button className="primary mini" disabled={busy || !!voiding} onClick={() => start("payment")}>Record payment</button>
        {Number(a.received) > 0 && <button className="mini" disabled={busy || !!voiding} onClick={() => start("refund")}>Record refund</button>}
        {!DEMO && <a className="btn" href={link(`/statement?id=${pid}`)}>Statement</a>}</div> : (
        <form data-testid="payment-form" style={{ display: "grid", gap: 8, marginTop: 10 }}
          onSubmit={(e) => { e.preventDefault(); f.kind === "writeoff" ? send(`/patients/${pid}/write-offs`, { claim_id: f.claim, amount: f.amount, reason: f.note }) : send(`/patients/${pid}/payments`, { kind: f.kind, amount: f.amount, method: f.method, note: f.note.trim() || null }); }}>
          <label>{f.kind === "payment" ? "Amount received ($)" : f.kind === "refund" ? "Amount given back ($)" : "Amount the patient no longer owes ($)"}<input autoFocus required type="number" min="0.01" max="100000" step="0.01" value={f.amount} onChange={(e) => setF({ ...f, amount: e.target.value })} /></label>
          {f.kind !== "writeoff" && <label>How<select value={f.method} onChange={(e) => setF({ ...f, method: e.target.value })}>{["card", "cash", "check", "other"].map((m) => <option key={m}>{m}</option>)}</select></label>}
          <label>{f.kind === "payment" ? "Note (optional)" : "Why"}<input required={f.kind !== "payment"} minLength={3} maxLength={300} value={f.note} placeholder={f.kind === "payment" ? "e.g. copay, check number" : f.kind === "refund" ? "e.g. paid twice" : "e.g. financial hardship, our mistake"} onChange={(e) => setF({ ...f, note: e.target.value })} /></label>
          <p className="muted sm" style={{ margin: 0 }}>{f.kind !== "writeoff" ? "This only records it. Take the money on your card terminal or in cash first."
            : <>For the visit of {a.visits.find((v: any) => v.claim_id === f.claim)?.date_of_service}. {limit && `A biller may write off up to ${usd(limit)} per patient in a year; above that an administrator does. `}Write off for this patient&apos;s own reasons, never as a routine: insurers forbid waiving copays as a habit.</>}</p>
          <div className="row"><button className="primary mini" disabled={busy}>Save</button><button type="button" className="mini" disabled={busy} onClick={cancel}>Cancel</button></div>
        </form>)}
      {err && <div className="alert bad" role="alert">{err}</div>}
    </div>
  );
}
