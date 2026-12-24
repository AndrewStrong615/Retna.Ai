"use client";
// Who owes the clinic money, oldest first, and who paid ahead (a copay before the payer answered, or money due back).
import { useEffect, useState } from "react";
import { api, DEMO, errText, link, role } from "@/lib/api";
import { Msg, Shell } from "@/components/Shell";
import { askBeforeLeaving } from "@/lib/keys";
import { LanguageChip } from "@/components/Language";
import { ClinicHours } from "@/components/ClinicHours";
import { owes, usd } from "@/components/Account";
import { TryAgain } from "@/components/TryAgain";

export default function Balances() {
  const [rows, setRows] = useState<any[] | null>(null);
  const [ahead, setAhead] = useState(false);
  const [lost, setLost] = useState("");   // why it could not be loaded
  const load = () => api("/balances").then((x) => { setRows(x); setLost(""); }).catch((x) => setLost(errText(x)));
  useEffect(() => void load(), []);
  const of = (a: boolean) => (rows ?? []).filter((r) => (Number(r.balance) < 0) === a);
  const shown = of(ahead);
  return (
    <Shell crumb={<b>Balances</b>}>
      <div className="ph"><div><h1>Balances</h1><div className="sub">{rows ? `${usd(of(false).reduce((n, r) => n + Number(r.balance), 0))} owed by patients` : !lost && "Loading..."}</div></div></div>
      <TryAgain what="The balances could not be loaded." err={lost} again={load} />
      <div className="tabs" role="tablist">{[false, true].map((a) => <button key={String(a)} role="tab" aria-selected={ahead === a} className={ahead === a ? "on" : ""} onClick={() => setAhead(a)}>{a ? "Paid ahead" : "Owes"}{rows && <b>{of(a).length}</b>}</button>)}</div>
      <table>
        <thead><tr><th>Patient</th><th>Phone</th><th>Balance</th><th>{ahead ? "" : "Owed since"}</th></tr></thead>
        <tbody>{shown.map((r) => <tr key={r.patient_id}><td><a className="nmlink" href={link(`/patient?id=${r.patient_id}`)}>{r.last_name}, {r.first_name}</a></td>
          <td className="muted">{r.phone} <LanguageChip p={r} /></td><td className="mono">{owes(r.balance)}{Number(r.waiting) > 0 && <div className="muted sm">{usd(r.waiting)} waits for a second insurer</div>}</td><td className="muted">{!ahead && r.owed_since}</td></tr>)}</tbody>
      </table>
      {rows && !shown.length && <p className="muted" style={{ padding: "12px 10px" }}>{ahead ? "Nobody has paid ahead." : "No patient owes anything."}</p>}
      {ahead && shown.length > 0 && <p className="muted sm">Usually a copay taken before the insurance answered. If the claim is finished and nothing waits for a second insurer, the money is due back: open the patient and record the refund.</p>}
      <BillingRules />
      {role() === "admin" && !DEMO && <><ClinicDetails /><ClinicHours /></>}
    </Shell>
  );
}

function BillingRules() {
  const [r, setR] = useState<any>(null);
  const [m, setM] = useState<{ text: string; cls: string } | null>(null);
  const [busy, setBusy] = useState(false), [lost, setLost] = useState("");
  const load = () => api("/clinic/billing-rules").then((x) => { setR(x); setLost(""); }).catch((x) => setLost(errText(x)));
  useEffect(() => void load(), []);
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
      <TryAgain what="The billing rules could not be loaded." err={lost} again={load} />
      <Msg m={m} />
    </form>
  );
}

const DETAILS = [["name", "Clinic name", 60], ["phone", "Phone", 40], ["address_line", "Street address", 55], ["city", "City", 30], ["state", "State (two letters)", 2], ["zip", "ZIP code", 10]] as const;

function ClinicDetails() {
  const [d, setD] = useState<any>(null);
  const [old, setOld] = useState<any>({});
  const [m, setM] = useState<{ text: string; cls: string } | null>(null);
  const [busy, setBusy] = useState(false), [lost, setLost] = useState("");
  const load = () => api("/clinic/details").then((x) => { setD(x); setOld(x); setLost(""); }).catch((x) => setLost(errText(x)));
  useEffect(() => void load(), []);
  const body = Object.fromEntries(DETAILS.map(([k]) => [k, d?.[k]]).filter(([k, v]) => (v ?? "") !== (old[k] ?? "")));      // only what was changed: another administrator may have corrected the rest
  const unsaved = Object.keys(body).length > 0;
  useEffect(() => askBeforeLeaving(() => unsaved ? "The clinic's details are not saved yet. Leave without saving them?" : "") as () => void, [unsaved]);
  const save = async (e: React.FormEvent) => {
    e.preventDefault(); setM(null);
    if (!unsaved) return setM({ text: "Nothing was changed.", cls: "ok" });
    setBusy(true);
    try { const x = await api("/clinic/details", { method: "PATCH", body }); setD(x); setOld(x); setM({ text: "Saved.", cls: "ok" }); } catch (x) { setM({ text: errText(x), cls: "bad" }); }
    setBusy(false);
  };
  return (
    <form className="box" data-testid="clinic-details" onSubmit={save} style={{ marginTop: 24, maxWidth: 560, display: "grid", gap: 8 }}>
      <h2>Your clinic</h2>
      <p className="muted sm" style={{ margin: 0 }}>Printed on the page patients take home and on letters. The name and address also go on insurance claims: write them as the insurers have them on file.</p>
      {d && <>{DETAILS.map(([k, label, max]) => <label key={k}>{label}<input required={!!old[k]} maxLength={max} value={d[k] ?? ""} onChange={(e) => { setM(null); setD({ ...d, [k]: e.target.value }); }} /></label>)}
        <div><button className="primary mini" disabled={busy}>Save clinic</button></div></>}
      <TryAgain what="The clinic's details could not be loaded." err={lost} again={load} />
      <Msg m={m} />
    </form>
  );
}
