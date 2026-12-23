"use client";
// Find a patient (any part of the name in any order, phone number, birthday) or register a new one. Before a second chart is made for
// someone the server names the charts that can already be this person (backend/app/patients.py `near`): the allergies stand on the old one.
import { useEffect, useRef, useState } from "react";
import { api, errText } from "@/lib/api";
import { born, startForm, type Patient } from "@/lib/people";
import { LanguageChip, LanguageFields } from "@/components/Language";

export type { Patient };
const EMPTY = { first_name: "", last_name: "", dob: "", sex: "U", phone: "", email: "", language: "", needs_interpreter: "", insurance_payer_id: "", insurance_member_id: "", primary_care_name: "", referring_name: "" };

/** Who this is, told apart by birthday and phone. */
export function Who({ p }: { p: Patient }) {
  return <span><b>{p.last_name}, {p.first_name}</b> <span className="m">· born <span className="mono">{born(p.dob)}</span>{p.phone && <> · <span className="mono">{p.phone}</span></>}
    {(p.former_names?.length ?? 0) > 0 && <> · formerly {p.former_names!.join(", ")}</>}</span> <LanguageChip p={p} /></span>;
}

export function PatientPicker({ onPick, action = "Select" }: { onPick: (p: Patient) => void; action?: string }) {
  const [q, setQ] = useState("");
  const [found, setFound] = useState<{ q: string; rows: Patient[] }>({ q: "", rows: [] });   // which words these rows answer
  const [form, setForm] = useState<typeof EMPTY | null>(null);
  const [dups, setDups] = useState<Patient[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const newest = useRef(0);

  useEffect(() => {
    const n = ++newest.current;   // a slow answer to earlier words never replaces a newer one
    if (!q.trim()) return setFound({ q, rows: [] });
    const t = setTimeout(() => api<Patient[]>("/patients/search", { body: { q } })
      .then((rows) => { if (n === newest.current) { setFound({ q, rows }); setErr(""); } }).catch((x) => { if (n === newest.current) setErr(errText(x)); }), 200);
    return () => clearTimeout(t);
  }, [q]);

  async function register(confirm = false) {
    if (busy) return;
    setErr(""); setBusy(true);
    const body = Object.fromEntries(Object.entries(form!).filter(([, v]) => v !== ""));
    try {
      const p = await api<Patient>("/patients" + (confirm ? "?confirm_new=true" : ""), { body });
      setForm(null); setDups([]); onPick(p);
    } catch (x: any) {
      if (x.detail?.possible_duplicates) setDups(x.detail.possible_duplicates);
      else setErr(errText(x));
    }
    setBusy(false);
  }
  const fill = (x: Partial<typeof EMPTY>) => { setForm({ ...form!, ...x }); setDups([]); };   // other details: ask again
  const f = (k: keyof typeof EMPTY, label: string, type = "text") => (
    <label>{label}<input type={type} value={form![k]} {...(type === "date" && { min: "1900-01-01", max: new Date().toLocaleDateString("en-CA") })} onChange={(e) => fill({ [k]: e.target.value })} /></label>
  );

  return (
    <div className="picker">
      <div className="row">
        <input style={{ flex: 1, minWidth: 220 }} placeholder="Name, phone number or birthday (1/22/1960)" value={q} autoComplete="off" autoFocus={action === "Book"}
          onChange={(e) => setQ(e.target.value)} aria-label="Search patients" />
        <button onClick={() => { setErr(""); setDups([]); setForm(form ? null : { ...EMPTY, ...startForm(q) }); }}>{form ? "Cancel" : "New patient"}</button>
      </div>
      {err && <p className="bad" role="alert">{err}</p>}
      {form && (
        <div className="card inset">
          <div className="grid">
            {f("first_name", "First name")}{f("last_name", "Last name")}{f("dob", "Date of birth", "date")}
            <label>Sex<select value={form.sex} onChange={(e) => fill({ sex: e.target.value })}>
              <option value="U">Unknown</option><option value="F">Female</option><option value="M">Male</option></select></label>
            {f("phone", "Phone")}{f("email", "Email")}<LanguageFields v={form} set={fill} />{f("insurance_payer_id", "Payer ID")}{f("insurance_member_id", "Member ID")}{f("primary_care_name", "Primary care doctor")}{f("referring_name", "Referring doctor")}
          </div>
          {dups.length > 0 && (
            <div className="alert warn" role="alert" data-testid="near-matches">
              <b>Is it one of these?</b> The chart on file has the allergies and the history. What you typed here is not added to it, and two charts cannot be joined later.
              {dups.map((d) => (
                <div key={d.patient_id} className="row" style={{ marginTop: 8 }}>
                  <span style={{ flex: 1 }}><Who p={d} />{d.why && <span className="m" style={{ display: "block" }}>{d.why}</span>}</span>
                  <button disabled={busy} onClick={() => { setForm(null); setDups([]); onPick(d); }}>Use this chart</button>
                </div>
              ))}
              <button className="link" disabled={busy} onClick={() => register(true)}>None of these: register a new patient</button>
            </div>
          )}
          <p />
          {dups.length === 0 && <button className="primary" disabled={busy || !form.first_name.trim() || !form.last_name.trim() || !form.dob} onClick={() => register()}>Register</button>}
        </div>
      )}
      {!form && found.rows.length > 0 && <div className="qlist" style={{ marginTop: 12 }}>
        {found.rows.map((p) => (
          <button key={p.patient_id} className="li" onClick={() => onPick(p)}>
            <span className="pav sm" aria-hidden="true">{p.first_name[0]}{p.last_name[0]}</span><Who p={p} />
            <span className="r"><span className="pill dark">{action}</span></span>
          </button>
        ))}</div>}
      {!form && !err && q.trim() && found.q === q && found.rows.length === 0 && <p className="muted" style={{ marginTop: 10 }}>No match. Try fewer letters, the phone number or the birthday, or press New patient.</p>}
      {!form && found.rows.length >= 50 && <p className="muted sm">Only the first 50 are shown. Type more of the name, or the birthday.</p>}
    </div>
  );
}
