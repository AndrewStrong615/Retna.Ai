"use client";
// Billing: each signed visit's claim and where it is with the clearinghouse (stub in dev).
import { useEffect, useState } from "react";
import { api, BASE } from "@/lib/api";

type Claim = { claim_id: string; first_name: string; last_name: string; date_of_service: string; total_charges: string;
  clearinghouse_status: string; clearinghouse_ref: string | null; status_detail: string | null; cpt_codes: { code: string; modifiers: string[] }[] };
const CLS: Record<string, string> = { accepted: "ok", rejected: "bad", error: "bad", pending: "warn" };

export default function Claims() {
  const [rows, setRows] = useState<Claim[]>([]);
  const [err, setErr] = useState("");
  useEffect(() => {
    const load = () => api<Claim[]>("/claims").then(setRows).catch((e) => setErr(e.message));
    load();
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
  }, []);
  return (
    <main>
      <a href={BASE + "/worklist"} className="muted">Back to today</a>
      <h1>Claims</h1>
      {err && <p className="bad">{err}</p>}
      <div className="card">
        <table>
          <thead><tr><th>Date</th><th>Patient</th><th>Codes</th><th>Charges</th><th>Status</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.claim_id}>
                <td>{r.date_of_service}</td>
                <td>{r.last_name}, {r.first_name}</td>
                <td>{r.cpt_codes.map((c) => [c.code, ...c.modifiers].join("-")).join(", ")}</td>
                <td>${r.total_charges}</td>
                <td><span className={CLS[r.clearinghouse_status] ?? ""}>{r.clearinghouse_status}</span>
                  {r.clearinghouse_ref && <div className="muted">{r.clearinghouse_ref}</div>}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {rows.length === 0 && <p className="muted">No claims yet.</p>}
      </div>
    </main>
  );
}
