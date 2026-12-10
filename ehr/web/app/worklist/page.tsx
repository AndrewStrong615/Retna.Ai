"use client";
// Today's visits, plus patient search to queue a new one.
import { useEffect, useState } from "react";
import { api, role, type Role } from "@/lib/api";

type Enc = { encounter_id: string; first_name: string; last_name: string; status: string; chief_complaint: string | null };
type Patient = { patient_id: string; first_name: string; last_name: string; dob: string };

export default function Worklist() {
  const [visits, setVisits] = useState<Enc[]>([]);
  const [patients, setPatients] = useState<Patient[]>([]);
  const [providers, setProviders] = useState<{ user_id: string; full_name: string }[]>([]);
  const [provider, setProvider] = useState("");
  const [q, setQ] = useState("");
  const [err, setErr] = useState("");
  const [me, setMe] = useState<Role | null>(null); // read after mount (sessionStorage is client-only)
  useEffect(() => setMe(role()), []);

  useEffect(() => {
    api<Enc[]>("/encounters").then(setVisits).catch((e) => setErr(e.message));
    api("/providers").then((p) => (setProviders(p), setProvider(p[0]?.user_id ?? ""))).catch(() => {});
  }, []);
  useEffect(() => {
    const t = setTimeout(() => api<Patient[]>(`/patients?q=${encodeURIComponent(q)}`).then(setPatients).catch(() => {}), 200);
    return () => clearTimeout(t);
  }, [q]);

  async function startVisit(p: Patient) {
    try {
      const e = await api("/encounters", { body: { patient_id: p.patient_id, provider_id: me === "provider" ? undefined : provider } });
      location.href = `/visit/${e.encounter_id}`;
    } catch (x: any) {
      setErr(x.message);
    }
  }

  return (
    <main>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h1>Today</h1>
        <div className="row">
          {me !== "technician" && <button onClick={() => (location.href = "/claims")}>Claims</button>}
          <button onClick={() => (sessionStorage.clear(), (location.href = "/"))}>Sign out</button>
        </div>
      </div>
      {err && <p className="bad">{err}</p>}
      <div className="card list">
        <h2>Visits</h2>
        {visits.length === 0 && <p className="muted">No visits yet today.</p>}
        {visits.map((v) => (
          <button key={v.encounter_id} onClick={() => (location.href = `/visit/${v.encounter_id}`)}>
            <span>{v.last_name}, {v.first_name} <span className="muted">{v.chief_complaint ?? ""}</span></span>
            <span className="pill">{v.status}</span>
          </button>
        ))}
      </div>
      <div className="card list">
        <h2>Start a visit</h2>
        <div className="row" style={{ marginBottom: 12 }}>
          <input style={{ flex: 2, minWidth: 220 }} placeholder="Search last name" value={q} onChange={(e) => setQ(e.target.value)} />
          {me !== "provider" && (
            <select style={{ flex: 1, minWidth: 180 }} value={provider} onChange={(e) => setProvider(e.target.value)} aria-label="Provider">
              {providers.map((p) => <option key={p.user_id} value={p.user_id}>{p.full_name}</option>)}
            </select>
          )}
        </div>
        {patients.map((p) => (
          <button key={p.patient_id} onClick={() => startVisit(p)}>
            <span>{p.last_name}, {p.first_name} <span className="muted">DOB {p.dob}</span></span>
            <span>Start</span>
          </button>
        ))}
      </div>
    </main>
  );
}
