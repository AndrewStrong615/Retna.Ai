"use client";
// Billing: claims needing a person first (review queue), then every claim's trip through the
// (test) clearinghouse: 999 and 277CA acknowledgements, 835 payment or denial, resubmission.
import { useEffect, useState } from "react";
import { api, errText, link } from "@/lib/api";
import { Msg, Shell } from "@/components/Shell";

const CLS: Record<string, string> = { accepted: "ok", paid: "ok", rejected: "bad", denied: "bad", error: "bad", review: "warn", pending: "warn", queued: "warn", submitting: "warn" };

export default function Claims() {
  const [rows, setRows] = useState<any[]>([]);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const load = (background = false) => api("/claims", { background }).then(setRows).catch((x) => setMsg({ text: errText(x), cls: "bad" }));
  useEffect(() => { load(); const t = setInterval(() => load(true), 5000); return () => clearInterval(t); }, []);
  const act = async (id: string, what: string) => {
    try { await api(`/claims/${id}/${what}`, { method: "POST" }); setMsg({ text: `Claim ${id.slice(0, 8)}: ${what} done`, cls: "ok" }); load(); }
    catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
  };
  const review = rows.filter((r) => r.clearinghouse_status === "review");
  const codes = (r: any) => r.cpt_codes.map((c: any) => [c.code, ...c.modifiers].join("-")).join(", ");
  return (
    <Shell title="Claims">
      <Msg m={msg} />
      <p className="muted">Clearinghouse: test adapter only. Nothing is sent to a payer; acknowledgements and payments are simulated and labelled (stub).</p>
      {review.length > 0 && (
        <div className="card"><h2>Needs review ({review.length})</h2>
          {review.map((r) => (
            <div key={r.claim_id} className="alert warn">
              <div className="row between"><b>{r.last_name}, {r.first_name} · {r.date_of_service} · ${r.total_charges}</b>
                <button className="primary" onClick={() => act(r.claim_id, "approve")}>Approve and submit</button></div>
              <div>{codes(r)}</div>
              {r.review_reasons.map((x: string) => <div key={x} className="muted">{x}</div>)}
              <a href={link(`/visit?id=${r.encounter_id}`)}>Open the signed note</a>
            </div>))}
        </div>)}
      <div className="card">
        <table>
          <thead><tr><th>Date</th><th>Patient</th><th>Codes</th><th>Charges</th><th>Status</th><th>Acknowledgements / payment</th><th /></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.claim_id}>
                <td>{r.date_of_service}</td><td>{r.last_name}, {r.first_name}</td><td>{codes(r)}</td><td>${r.total_charges}</td>
                <td><span className={"pill " + (CLS[r.clearinghouse_status] ?? "")}>{r.clearinghouse_status}</span>
                  {r.environment !== "production" && <div className="muted" title={r.coding_version ?? ""}>TEST claim: not sent to a payer</div>}</td>
                <td className="muted">{r.ack_999 && <div>999: {r.ack_999}</div>}{r.ack_277ca && <div>277CA: {r.ack_277ca}</div>}
                  {r.paid_amount != null && <div>paid ${r.paid_amount}, patient owes ${r.patient_responsibility}</div>}
                  {r.denial_code && <div className="bad">denied {r.denial_code}</div>}{r.status_detail && <div>{r.status_detail}</div>}</td>
                <td>{r.clearinghouse_status === "accepted" && <button onClick={() => act(r.claim_id, "remit")}>Post 835</button>}
                  {["denied", "rejected", "error"].includes(r.clearinghouse_status) && <button onClick={() => act(r.claim_id, "resubmit")}>Resubmit</button>}</td>
              </tr>))}
          </tbody>
        </table>
        {rows.length === 0 && <p className="muted">No claims yet.</p>}
      </div>
    </Shell>
  );
}
