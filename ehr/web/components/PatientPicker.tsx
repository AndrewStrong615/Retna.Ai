"use client";
// Find a patient (any part of the name in any order, phone number, birthday) or register a new one. Before a second chart is made for
// someone the server names the charts that can already be this person (backend/app/patients.py `near`): the allergies stand on the old one.
import { useEffect, useRef, useState } from "react";
import { api, DEMO, errText } from "@/lib/api";
import { askBeforeLeaving } from "@/lib/keys";
import { born, startForm, type Patient } from "@/lib/people";
import { INSURED, MoreInsurance, toSend } from "@/components/Insurance";
import { LanguageChip, LanguageFields } from "@/components/Language";
import { TryAgain } from "@/components/TryAgain";

export type { Patient };
const EMPTY = { first_name: "", last_name: "", dob: "", sex: "U", phone: "", email: "", language: "", needs_interpreter: "", insurance_payer_id: "", insurance_member_id: "", primary_care_name: "", referring_name: "", ...(Object.fromEntries(INSURED.map((k) => [k, ""])) as {}) };

/** Who this is, told apart by birthday and phone. */
export function Who({ p }: { p: Patient }) {
  return <span><b>{p.last_name}, {p.first_name}</b> <span className="m">· born <span className="mono">{born(p.dob)}</span>{p.phone && <> · <span className="mono">{p.phone}</span></>}
    {(p.former_names?.length ?? 0) > 0 && <> · formerly {p.former_names!.join(", ")}</>}</span> <LanguageChip p={p} /></span>;
}

export function PatientPicker({ onPick, action = "Select", find }: { onPick: (p: Patient) => unknown; action?: string; find?: boolean }) {   // find: a chart that exists, nobody new
  const [q, setQ] = useState("");
  const [found, setFound] = useState<{ q: string; rows: Patient[] }>({ q: "", rows: [] });   // which words these rows answer
  const [form, setForm] = useState<typeof EMPTY | null>(null);
  const [dups, setDups] = useState<Patient[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(""), [lost, setLost] = useState("");   // lost: why the search got no answer
  const newest = useRef(0), typed = useRef(false);
  useEffect(() => askBeforeLeaving(() => (typed.current ? "The new patient is not registered yet. Leave and lose what you typed?" : "")), []);

  const search = (n: number) => api<Patient[]>("/patients/search", { body: { q } })   // a slow answer to earlier words never replaces a newer one
    .then((rows) => { if (n === newest.current) { setFound({ q, rows }); setLost(""); } }).catch((x) => { if (n === newest.current) setLost(errText(x)); });
  useEffect(() => {
    const n = ++newest.current; setLost("");
    if (!q.trim()) { setErr(""); return setFound({ q, rows: [] }); }
    const t = setTimeout(() => void search(n), 200);
    return () => clearTimeout(t);
  }, [q]);

  // one press, one visit: what a press starts (a walk-in's visit, the next page) can take a moment
  async function pick(p: Patient, registered = false) {
    if (busy && !registered) return;
    setBusy(true); typed.current = false;
    await onPick(p);
    setTimeout(() => setBusy(false), 1500);
  }
  async function register(confirm = false) {
    if (busy) return;
    setErr(""); setBusy(true);
    try {
      const body = { ...toSend(form!, Object.entries(form!).filter(([, v]) => v !== "").map(([k]) => k)), ...(confirm && { seen: dups.map((d) => d.patient_id) }) };   // the yes is about these charts, not about one made meanwhile
      const p = await api<Patient>("/patients" + (confirm ? "?confirm_new=true" : ""), { body });
      typed.current = false; setForm(null); setDups([]); setQ("");
      return void pick(p, true);
    } catch (x: any) {
      if (x.detail?.possible_duplicates) setDups(x.detail.possible_duplicates);
      else setErr(errText(x));
    }
    setBusy(false);
  }
  const fill = (x: Partial<typeof EMPTY>) => { setForm({ ...form!, ...x }); setDups([]); typed.current = true; };   // other details: ask again
  const f = (k: keyof typeof EMPTY, label: string, type = "text") => (
    <label>{label}<input type={type} value={form![k]} {...(type === "date" && { min: "1900-01-01", max: new Date().toLocaleDateString("en-CA") })} onChange={(e) => fill({ [k]: e.target.value })} /></label>
  );

  return (
    <div className="picker">
      <div className="row">
        <input style={{ flex: 1, minWidth: 220 }} placeholder="Name, phone number or birthday (1/22/1960)" value={q} autoComplete="off" autoFocus={action === "Book"}
          onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && !form && found.q === q && found.rows.length === 1 && !found.rows[0].loose) pick(found.rows[0]); }} aria-label="Search patients" />
        {!find && <button disabled={busy} onClick={() => { typed.current = false; setErr(""); setDups([]); setForm(form ? null : { ...EMPTY, ...startForm(q) }); }}>{form ? "Cancel" : "New patient"}</button>}
      </div>
      {err && <p className="bad" role="alert">{err}</p>}
      <TryAgain what="The search got no answer." err={lost} again={() => search(++newest.current)} />
      {form && (
        <fieldset className="card inset" disabled={busy} style={{ minWidth: 0 }}>
          <div className="grid">
            {f("first_name", "First name")}{f("last_name", "Last name")}{f("dob", "Date of birth", "date")}
            <label>Sex<select value={form.sex} onChange={(e) => fill({ sex: e.target.value })}>
              <option value="U">Unknown</option><option value="F">Female</option><option value="M">Male</option></select></label>
            {f("phone", "Phone")}{f("email", "Email")}<LanguageFields v={form} set={fill} />{f("insurance_payer_id", "Payer ID")}{f("insurance_member_id", "Member ID")}{f("primary_care_name", "Primary care doctor")}{f("referring_name", "Referring doctor")}
          </div>
          {!DEMO && <MoreInsurance v={form} set={fill} />}
          {dups.length > 0 && (
            <div className="alert warn" role="alert" data-testid="near-matches">
              <b>Is it one of these?</b> The chart on file has the allergies and the history. What you typed here is not added to it.
              {dups.map((d) => (
                <div key={d.patient_id} className="row" style={{ marginTop: 8 }}>
                  <span style={{ flex: 1 }}><Who p={d} />{d.why && <span className="m" style={{ display: "block" }}>{d.why}</span>}</span>
                  <button onClick={() => { setForm(null); setDups([]); pick(d); }}>Use this chart</button>
                </div>
              ))}
              <button className="link" style={{ marginTop: 8 }} onClick={() => register(true)}>None of these: register a new patient</button>
            </div>
          )}
          <p />
          {dups.length === 0 && <button className="primary" disabled={!form.first_name.trim() || !form.last_name.trim() || !form.dob} onClick={() => register()}>Register</button>}
        </fieldset>
      )}
      {!form && found.rows.length > 0 && <div className="qlist" style={{ marginTop: 12, ...(found.q !== q && { opacity: .5 }) }}>
        {found.rows.map((p) => (
          <button key={p.patient_id} className="li" disabled={busy || found.q !== q} onClick={() => pick(p)}>
            <span className="pav sm" aria-hidden="true">{p.first_name[0]}{p.last_name[0]}</span><Who p={p} />
            <span className="r"><span className="pill dark">{action}</span></span>
          </button>
        ))}</div>}
      {!form && !err && !lost && q.trim() && found.q !== q && <p className="muted sm" role="status">Searching…</p>}
      {!form && !err && q.trim() && found.q === q && found.rows.length === 0 && <p className="muted" style={{ marginTop: 10 }}>No match. Try fewer letters, the phone number or the birthday{find ? "." : ", or press New patient."}</p>}
      {!form && found.rows.length >= 50 && <p className="muted sm">Only the first 50 are shown. Type more of the name, or the birthday.</p>}
    </div>
  );
}
