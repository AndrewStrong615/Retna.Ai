"use client";
// Technician intake: measurements once, each tied to its eye; allergies and medications reconciled.
// A value that differs from one already on file is not overwritten silently: both are shown.
import { useEffect, useState } from "react";
import { api, errText, go, qs } from "@/lib/api";
import { Msg, Shell } from "@/components/Shell";
import { ChartLists } from "@/components/ChartLists";

const FIELDS: [string, string, string][] = [
  ["va_sc", "VA uncorrected", "20/20, CF, HM, LP, NLP"], ["va_cc", "VA corrected", "20/20 ..."],
  ["iop", "IOP (mmHg)", "e.g. 16"], ["pupils", "Pupils", "e.g. PERRL, no APD"],
];

export default function Intake() {
  const [id, setId] = useState("");
  const [enc, setEnc] = useState<any>(null);
  const [v, setV] = useState<Record<string, string>>({});
  const [conflicts, setConflicts] = useState<Record<string, { on_file: string; new: string }> | null>(null);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  useEffect(() => setId(qs("id")), []);
  const load = () => api(`/encounters/${id}`).then((e) => {
    setEnc(e);
    const keys = FIELDS.flatMap(([k]) => [`${k}_od`, `${k}_os`]).concat("eom");
    setV(Object.fromEntries(keys.map((k) => [k, e.findings?.[k]?.toString() ?? ""])));
  }).catch((x) => setMsg({ text: errText(x), cls: "bad" }));
  useEffect(() => void (id && load()), [id]);

  async function save(confirm = false): Promise<boolean> {
    const body: Record<string, string | number | null> = {};
    for (const [k, val] of Object.entries(v)) {
      const before = enc.findings?.[k]?.toString() ?? "";
      if (val.trim() === before) continue;                     // send only what changed
      body[k] = !val.trim() ? null : k.startsWith("iop") ? Number(val) : k.startsWith("va") ? val.trim().toUpperCase() : val.trim();
    }
    if (!Object.keys(body).length) return true;
    try {
      await api(`/encounters/${id}/findings${confirm ? "?confirm=true" : ""}`, { method: "PUT", body });
      setConflicts(null); setMsg({ text: "Saved", cls: "ok" }); load();
      return true;
    } catch (x: any) {
      if (x.detail?.conflicts) setConflicts(x.detail.conflicts); else setMsg({ text: errText(x), cls: "bad" });
      return false;
    }
  }
  async function done() {
    try { await api(`/encounters/${id}/intake-done`, { method: "POST" }); go("/worklist"); }
    catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
  }

  if (!enc) return <Shell><p className="muted">Loading...</p><Msg m={msg} /></Shell>;
  const locked = ["signed", "billed"].includes(enc.status);
  return (
    <Shell>
      <div className="row between">
        <div><h1 style={{ marginBottom: 0 }}>{enc.last_name}, {enc.first_name}</h1>
          <span className="muted">DOB {enc.dob} · {enc.chief_complaint ?? "no reason given"}</span></div>
        {enc.intake_done_at && <span className="pill ok">intake complete</span>}
      </div>
      <Msg m={msg} />
      <div className="card">
        <h2>Measurements</h2>
        <table>
          <thead><tr><th /><th>OD (right)</th><th>OS (left)</th></tr></thead>
          <tbody>
            {FIELDS.map(([k, label, ph]) => (
              <tr key={k}><td>{label}</td>
                {["od", "os"].map((e) => (
                  <td key={e}><input value={v[`${k}_${e}`] ?? ""} placeholder={ph} disabled={locked} aria-label={`${label} ${e.toUpperCase()}`}
                    inputMode={k === "iop" ? "numeric" : "text"} onChange={(ev) => setV({ ...v, [`${k}_${e}`]: ev.target.value })} /></td>))}
              </tr>
            ))}
            <tr><td>Motility (EOM)</td><td colSpan={2}><input value={v.eom ?? ""} placeholder="e.g. full OU" disabled={locked} aria-label="EOM"
              onChange={(ev) => setV({ ...v, eom: ev.target.value })} /></td></tr>
          </tbody>
        </table>
        {conflicts && (
          <div className="alert warn" role="alert">
            <b>Different from what is already on file:</b>
            {Object.entries(conflicts).map(([k, c]) => <div key={k}>{k.replace(/_/g, " ").toUpperCase()}: on file <b>{c.on_file}</b>, you entered <b>{c.new}</b></div>)}
            <div className="row" style={{ marginTop: 8 }}>
              <button onClick={() => save(true)}>Replace with my values (both kept in the audit log)</button>
              <button className="link" onClick={() => { setV({ ...v, ...Object.fromEntries(Object.entries(conflicts).map(([k, c]) => [k, c.on_file])) }); setConflicts(null); }}>Keep what is on file</button>
            </div>
          </div>
        )}
        <p />
        <div className="row">
          <button onClick={() => save()} disabled={locked}>Save</button>
          <button className="primary" onClick={async () => { if (await save()) await done(); }} disabled={locked}>Save and send to doctor</button>
        </div>
      </div>
      <div className="card">
        <h2>Reconcile with the patient</h2>
        <ChartLists pid={enc.patient_id} lists={enc.context} onChange={load} />
      </div>
    </Shell>
  );
}
