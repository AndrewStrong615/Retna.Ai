"use client";
// Technician intake: measurements once, each tied to its eye; allergies and medications reconciled.
// A value that differs from one already on file is not overwritten silently: both are shown.
import { useEffect, useState } from "react";
import { api, errText, go, qs } from "@/lib/api";
import { Msg, Shell } from "@/components/Shell";
import { CancelledView, CLOSED } from "@/components/CancelVisit";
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
  const locked = CLOSED.includes(enc.status);
  const keys = FIELDS.flatMap(([k]) => [`${k}_od`, `${k}_os`]);
  const filled = keys.filter((k) => (v[k] ?? "").trim()).length;
  const ini = `${enc.first_name?.[0] ?? ""}${enc.last_name?.[0] ?? ""}`;
  const age = enc.dob ? Math.floor((Date.now() - new Date(enc.dob).getTime()) / 3.15576e10) : null;
  const send = async () => { if (await save()) await done(); };
  // one box per eye, the same four measurements in each (2 x 2), so the technician fills OD then OS without crossing
  const eyeBox = (e: "od" | "os") => (
    <div className="box"><h3><span className={e}>{e.toUpperCase()}</span> {e === "od" ? "Right eye" : "Left eye"}</h3>
      <div className="grid2s">
        {FIELDS.map(([k, label, ph]) => (
          <label key={k} className="fld">{label.replace("VA ", "Vision ").replace(" (mmHg)", "")}
            <span className="inw"><input value={v[`${k}_${e}`] ?? ""} placeholder={ph} disabled={locked} aria-label={`${label} ${e.toUpperCase()}`}
              inputMode={k === "iop" ? "numeric" : "text"} onChange={(ev) => setV({ ...v, [`${k}_${e}`]: ev.target.value })} />{k === "iop" && <span className="u">mmHg</span>}</span></label>))}
      </div></div>);
  return (
    <Shell crumb={<><span>Intake</span><span aria-hidden="true">›</span><b>{enc.last_name}, {enc.first_name}</b></>}
      right={enc.intake_done_at ? <span className="chipl"><i />intake complete</span> : undefined}>
      <div className="ph"><div className="who2p"><span className="pav" aria-hidden="true">{ini}</span>
        <div><h1 className="nm">{enc.last_name}, {enc.first_name}</h1>
          <div className="meta">{age != null && `${age} y · `}DOB {enc.dob} · {enc.chief_complaint ?? "no reason given"}</div></div></div>
        <div className="r"><button onClick={() => save()} disabled={locked}>Save</button>
          <button className="primary" onClick={send} disabled={locked}>Save and send to doctor</button></div></div>
      <div className="bar" role="progressbar" aria-label="Measurements filled" aria-valuemin={0} aria-valuemax={keys.length} aria-valuenow={filled} style={{ margin: "4px 0 22px" }}><i style={{ width: `${(100 * filled) / keys.length}%` }} /></div>
      {enc.status === "cancelled" && <CancelledView enc={enc} />}
      <Msg m={msg} />
      <div className="grid2c">{eyeBox("od")}{eyeBox("os")}</div>
      <label className="fld" style={{ marginTop: 14 }}>Motility (EOM), both eyes
        <input value={v.eom ?? ""} placeholder="e.g. full OU" disabled={locked} aria-label="EOM" onChange={(ev) => setV({ ...v, eom: ev.target.value })} /></label>
      {conflicts && (
        <div className="callout" role="alert" style={{ marginTop: 16 }}>
          <b>Different from what is already on file:</b>
          {Object.entries(conflicts).map(([k, c]) => <div key={k}>{k.replace(/_/g, " ").toUpperCase()}: on file <b>{c.on_file}</b>, you entered <b>{c.new}</b></div>)}
          <div className="row" style={{ marginTop: 10, gap: 8 }}>
            <button className="primary mini" onClick={() => { setV({ ...v, ...Object.fromEntries(Object.entries(conflicts).map(([k, c]) => [k, c.on_file])) }); setConflicts(null); }}>Keep what is on file</button>
            <button className="mini" onClick={() => save(true)}>Replace with my values (both kept in the audit log)</button>
          </div>
        </div>
      )}
      <div className="box" style={{ marginTop: 16 }}>
        <h3>Reconcile with the patient <span className="r">allergies, medications, problems</span></h3>
        <ChartLists pid={enc.patient_id} lists={enc.context} onChange={load} />
      </div>
    </Shell>
  );
}
