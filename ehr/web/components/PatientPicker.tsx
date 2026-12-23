"use client";
// Find a patient (last name, "last, first" or DOB) or register a new one. A new registration whose
// last name + DOB is already on file shows the existing chart(s) first, so duplicates are not created by accident.
import { useEffect, useState } from "react";
import { api, errText } from "@/lib/api";
import { LanguageChip, LanguageFields } from "@/components/Language";

export type Patient = { patient_id: string; first_name: string; last_name: string; dob: string; language?: string | null; needs_interpreter?: boolean | null };
const EMPTY = { first_name: "", last_name: "", dob: "", sex: "U", phone: "", email: "", language: "", needs_interpreter: "", insurance_payer_id: "", insurance_member_id: "", primary_care_name: "", referring_name: "" };

export function PatientPicker({ onPick, action = "Select" }: { onPick: (p: Patient) => void; action?: string }) {
  const [q, setQ] = useState("");
  const [rows, setRows] = useState<Patient[]>([]);
  const [form, setForm] = useState<typeof EMPTY | null>(null);
  const [dups, setDups] = useState<Patient[]>([]);
  const [err, setErr] = useState("");

  useEffect(() => {
    if (!q.trim()) return setRows([]);
    const t = setTimeout(() => api<Patient[]>("/patients/search", { body: { q } }).then(setRows).catch((x) => setErr(errText(x))), 200);
    return () => clearTimeout(t);
  }, [q]);

  async function register(confirm = false) {
    setErr("");
    const body = Object.fromEntries(Object.entries(form!).filter(([, v]) => v !== ""));
    try {
      onPick(await api<Patient>("/patients" + (confirm ? "?confirm_new=true" : ""), { body }));
      setForm(null); setDups([]);
    } catch (x: any) {
      if (x.detail?.possible_duplicates) setDups(x.detail.possible_duplicates);
      else setErr(errText(x));
    }
  }
  const f = (k: keyof typeof EMPTY, label: string, type = "text") => (
    <label>{label}<input type={type} value={form![k]} onChange={(e) => setForm({ ...form!, [k]: e.target.value })} /></label>
  );

  return (
    <div className="picker">
      <div className="row">
        <input style={{ flex: 1, minWidth: 220 }} placeholder="Search: last name, 'last, first' or YYYY-MM-DD" value={q}
          onChange={(e) => setQ(e.target.value)} aria-label="Search patients" />
        <button onClick={() => setForm(form ? null : { ...EMPTY, last_name: q.split(",")[0].trim() })}>{form ? "Cancel" : "New patient"}</button>
      </div>
      {err && <p className="bad">{err}</p>}
      {form && (
        <div className="card inset">
          <div className="grid">
            {f("first_name", "First name")}{f("last_name", "Last name")}{f("dob", "Date of birth", "date")}
            <label>Sex<select value={form.sex} onChange={(e) => setForm({ ...form, sex: e.target.value })}>
              <option value="U">Unknown</option><option value="F">Female</option><option value="M">Male</option></select></label>
            {f("phone", "Phone")}{f("email", "Email")}<LanguageFields v={form} set={(x) => setForm({ ...form, ...x })} />{f("insurance_payer_id", "Payer ID")}{f("insurance_member_id", "Member ID")}{f("primary_care_name", "Primary care doctor")}{f("referring_name", "Referring doctor")}
          </div>
          {dups.length > 0 && (
            <div className="alert warn">
              <b>Already on file with this last name and date of birth.</b> Using that chart keeps its details: what you typed here is not added to it.
              {dups.map((d) => (
                <div key={d.patient_id} className="row" style={{ marginTop: 8 }}>
                  <span style={{ flex: 1 }}>{d.last_name}, {d.first_name} · DOB {d.dob} <LanguageChip p={d} /></span>
                  <button onClick={() => (onPick(d), setForm(null), setDups([]))}>Use this chart</button>
                </div>
              ))}
              <button className="link" onClick={() => register(true)}>Different person: register anyway</button>
            </div>
          )}
          <p />
          <button className="primary" disabled={!form.first_name || !form.last_name || !form.dob} onClick={() => register()}>Register</button>
        </div>
      )}
      {rows.length > 0 && <div className="qlist" style={{ marginTop: 12 }}>
        {rows.map((p) => (
          <button key={p.patient_id} className="li" onClick={() => onPick(p)}>
            <span className="pav sm" aria-hidden="true">{p.first_name[0]}{p.last_name[0]}</span>
            <span><b>{p.last_name}, {p.first_name}</b> <span className="m">· DOB <span className="mono">{p.dob}</span></span></span>
            <span className="r"><span className="pill dark">{action}</span></span>
          </button>
        ))}</div>}
      {q.trim() && rows.length === 0 && <p className="muted" style={{ marginTop: 10 }}>No match. Use New patient to register.</p>}
    </div>
  );
}
