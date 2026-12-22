"use client";
// Who owes the clinic money, oldest first, and who paid ahead (a copay before the payer answered, or money due back).
import { useEffect, useState } from "react";
import { api, errText, link, role } from "@/lib/api";
import { Msg, Shell } from "@/components/Shell";
import { LanguageChip } from "@/components/Language";
import { owes, usd } from "@/components/Account";

export default function Balances() {
  const [rows, setRows] = useState<any[] | null>(null);
  const [ahead, setAhead] = useState(false);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  useEffect(() => void api("/balances").then(setRows).catch((x) => setMsg({ text: errText(x), cls: "bad" })), []);
  const of = (a: boolean) => (rows ?? []).filter((r) => (Number(r.balance) < 0) === a);
  const shown = of(ahead);
  return (
    <Shell crumb={<b>Balances</b>}>
      <div className="ph"><div><h1>Balances</h1><div className="sub">{rows ? `${usd(of(false).reduce((n, r) => n + Number(r.balance), 0))} owed by patients` : "Loading..."}</div></div></div>
      <Msg m={msg} />
      <div className="tabs" role="tablist">{[false, true].map((a) => <button key={String(a)} role="tab" aria-selected={ahead === a} className={ahead === a ? "on" : ""} onClick={() => setAhead(a)}>{a ? "Paid ahead" : "Owes"}<b>{of(a).length}</b></button>)}</div>
      <table>
        <thead><tr><th>Patient</th><th>Phone</th><th>Balance</th><th>{ahead ? "" : "Owed since"}</th></tr></thead>
        <tbody>{shown.map((r) => <tr key={r.patient_id}><td><a className="nmlink" href={link(`/patient?id=${r.patient_id}`)}>{r.last_name}, {r.first_name}</a></td>
          <td className="muted">{r.phone} <LanguageChip p={r} /></td><td className="mono">{owes(r.balance)}</td><td className="muted">{!ahead && r.owed_since}</td></tr>)}</tbody>
      </table>
      {rows && !shown.length && <p className="muted" style={{ padding: "12px 10px" }}>{ahead ? "Nobody has paid ahead." : "No patient owes anything."}</p>}
      {ahead && shown.length > 0 && <p className="muted sm">Usually a copay taken before the insurance answered. If the claim is finished, the money is due back: open the patient and record the refund.</p>}
      <BillingRules />
    </Shell>
  );
}

function BillingRules() {
  const [r, setR] = useState<any>(null);
  const [m, setM] = useState<{ text: string; cls: string } | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => void api("/clinic/billing-rules").then(setR).catch((x) => setM({ text: errText(x), cls: "bad" })), []);
  const admin = role() === "admin";
  const save = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true); setM(null);
    try { setR(await api("/clinic/billing-rules", { method: "PUT", body: { writeoff_limit: r.writeoff_limit, self_pay_discount: Number(r.self_pay_discount) } })); setM({ text: "Rules saved. Visits already billed keep their amount.", cls: "ok" }); }
    catch (x) { setM({ text: errText(x), cls: "bad" }); }
    setBusy(false);
  };
  return (
    <form className="box" data-testid="billing-rules" onSubmit={save} style={{ marginTop: 24, maxWidth: 560, display: "grid", gap: 8 }}>
      <h2>Billing rules{!admin && <span className="r">Set by your administrator</span>}</h2>
      {r && <><label>A biller may write off per patient in a year ($)<input type="number" required min="0" max="100000" step="0.01" disabled={!admin} value={r.writeoff_limit} onChange={(e) => setR({ ...r, writeoff_limit: e.target.value })} /></label>
        <label>Discount for patients without insurance (%)<input type="number" required min="0" max="90" step="1" disabled={!admin} value={r.self_pay_discount} onChange={(e) => setR({ ...r, self_pay_discount: e.target.value })} /></label>
        {admin && <div><button className="primary mini" disabled={busy}>Save rules</button></div>}</>}
      <Msg m={m} />
    </form>
  );
}
