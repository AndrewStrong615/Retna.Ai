"use client";
// Allergies, medications and problems, with their source and date, and quick add (intake reconciliation).
import { useEffect, useState } from "react";
import { api, errText } from "@/lib/api";
import { day, EYE } from "./Shell";

type Lists = { allergies: any[]; medications: any[]; problems?: any[] };   // problems: absent for the front desk

export function ChartLists({ pid, lists, onChange, edit = true, canStop = true, onTyping }: { pid: string; lists: Lists; onChange: () => void; edit?: boolean; canStop?: boolean; onTyping?: (unsaved: boolean) => void }) {
  const [add, setAdd] = useState<"" | "allergies" | "medications" | "problems">("");
  const [v, setV] = useState<Record<string, string>>({});
  const [err, setErr] = useState("");
  const typing = !!add && !!(v.a?.trim() || v.b?.trim());
  useEffect(() => onTyping?.(typing), [typing]);
  async function save() {
    setErr("");
    const body = add === "allergies" ? { substance: v.a, reaction: v.b || undefined }
      : add === "medications" ? { name: v.a, sig: v.b || undefined, eye: v.eye || "NA" }
      : { description: v.a, code: v.b ? v.b.toUpperCase() : undefined, eye: v.eye || "NA" };
    try { await api(`/patients/${pid}/${add}`, { body }); setAdd(""); setV({}); onChange(); } catch (x) { setErr(errText(x)); }
  }
  async function stop(id: string) {
    try { await api(`/medications/${id}/stop`, { method: "POST" }); onChange(); } catch (x) { setErr(errText(x)); }
  }
  const src = (r: any) => <span className="src">{r.source} · {day(r.recorded_at)}</span>;
  const head = (k: typeof add, label: string) => (
    <div className="row between"><h3>{label}</h3>{edit && <button className="link" onClick={() => (setAdd(add === k ? "" : k), setV({}))}>{add === k ? "Cancel" : "Add"}</button>}</div>
  );
  const form = (a: string, b: string, eye = false) => (
    <div className="row" style={{ marginBottom: 8 }}>
      <input placeholder={a} value={v.a ?? ""} onChange={(e) => setV({ ...v, a: e.target.value })} style={{ flex: 2 }} aria-label={a} />
      <input placeholder={b} value={v.b ?? ""} onChange={(e) => setV({ ...v, b: e.target.value })} style={{ flex: 2 }} aria-label={b} />
      {eye && <select value={v.eye ?? "NA"} onChange={(e) => setV({ ...v, eye: e.target.value })} style={{ flex: 1 }} aria-label="Eye">
        {["NA", "OD", "OS", "OU"].map((x) => <option key={x} value={x}>{x === "NA" ? "no eye" : x}</option>)}</select>}
      <button className="primary" disabled={!v.a} onClick={save}>Save</button>
    </div>
  );
  return (
    <div className="lists">
      {err && <p className="bad">{err}</p>}
      <section>
        {head("allergies", "Allergies")}
        {add === "allergies" && form("Substance (e.g. sulfa)", "Reaction")}
        {lists.allergies.length === 0 ? <p className="muted">None recorded (ask the patient).</p> :
          lists.allergies.map((a) => <div key={a.allergy_id} className="item"><span className="chip bad">{a.substance}</span> {a.reaction} {src(a)}</div>)}
      </section>
      <section>
        {head("medications", "Medications")}
        {add === "medications" && form("Medication", "Directions (sig)", true)}
        {lists.medications.length === 0 ? <p className="muted">None recorded.</p> :
          lists.medications.map((m) => (
            <div key={m.med_id} className={"item" + (m.status === "stopped" ? " struck" : "")}>
              <b>{m.name}</b> {EYE(m.eye)} {m.sig} {src(m)}
              {m.erx_status === "not-sent" || m.erx_status === "failed" ? <span className="chip warn">not sent to pharmacy</span> : null}
              {edit && canStop && m.status === "active" && <button className="link" onClick={() => stop(m.med_id)}>Stop</button>}
            </div>))}
      </section>
      {lists.problems && <section>
        {head("problems", "Problems / diagnoses")}
        {add === "problems" && form("Problem", "ICD-10 (optional)", true)}
        {lists.problems.length === 0 ? <p className="muted">None recorded.</p> :
          lists.problems.map((p) => <div key={p.problem_id} className="item">{p.description} {EYE(p.eye)} <span className="muted">{p.code}</span> {src(p)}</div>)}
      </section>}
    </div>
  );
}
