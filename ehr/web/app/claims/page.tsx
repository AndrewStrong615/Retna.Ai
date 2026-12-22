"use client";
// Billing: claims needing a person first (review queue), then every claim's trip through the
// (test) clearinghouse: 999 and 277CA acknowledgements, 835 payment or denial, correction (a new claim that replaces the old one) or resending.
import { Fragment, useEffect, useState } from "react";
import { api, errText, link, role } from "@/lib/api";
import { billing, ClaimDetail, CORRECTABLE } from "@/components/ClaimDetail";
import { Msg, Shell } from "@/components/Shell";

const CLS: Record<string, string> = { accepted: "ok", paid: "ok", rejected: "bad", denied: "bad", error: "bad", review: "warn", pending: "warn", queued: "warn", submitting: "warn" };

export default function Claims() {
  const [rows, setRows] = useState<any[]>([]);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const [tab, setTab] = useState<number | null>(null);
  const [open, setOpen] = useState<{ id: string; edit: boolean } | null>(null);
  const load = (background = false) => api("/claims", { background }).then(setRows).catch((x) => setMsg({ text: errText(x), cls: "bad" }));
  useEffect(() => { load(); const t = setInterval(() => load(true), 5000); return () => clearInterval(t); }, []);
  const act = async (id: string, what: string) => {
    try { await api(`/claims/${id}/${what}`, { method: "POST" }); setMsg({ text: `Claim ${id.slice(0, 8)}: ${what} done`, cls: "ok" }); load(); }
    catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
  };
  const show = (id: string, edit: boolean) => { setTab(t); setOpen({ id, edit }); };   // stay on this tab: a poll must not close a half-filled form
  const review = rows.filter((r) => r.clearinghouse_status === "review");
  const codes = (r: any) => r.cpt_codes.map((c: any) => [c.code, ...c.modifiers].join("-")).join(" · ");
  const GROUPS: [string, (r: any) => boolean][] = [
    ["Needs review", (r) => r.clearinghouse_status === "review"],
    ["Sent", (r) => !["review", "paid", "denied", "rejected", "error"].includes(r.clearinghouse_status)],
    ["Paid", (r) => r.clearinghouse_status === "paid"],
    ["Denied", (r) => ["denied", "rejected", "error"].includes(r.clearinghouse_status)],
    ["All", () => true],
  ];
  const t = tab ?? (review.length ? 0 : 4);
  const shown = rows.filter(GROUPS[t][1]);
  const billed = rows.reduce((n, r) => n + Number(r.total_charges || 0), 0);
  return (
    <Shell crumb={<b>Claims</b>} right={<span className="chipl">Test clearinghouse · nothing sent to payers</span>}>
      <div className="ph"><div><h1>Claims</h1><div className="sub">${billed.toFixed(2)} billed · {review.length} need{review.length === 1 ? "s" : ""} you</div></div></div>
      <Msg m={msg} />
      <div className="tabs" role="tablist">{GROUPS.map(([l, f], k) => <button key={l} role="tab" aria-selected={t === k} className={t === k ? "on" : ""} onClick={() => setTab(k)}>{l}<b>{rows.filter(f).length}</b></button>)}</div>
      <table>
        <thead><tr><th>Date</th><th>Patient</th><th>Codes</th><th>Charge</th><th>Status</th><th>Why / acknowledgements</th><th /></tr></thead>
        <tbody>
          {shown.map((r) => (<Fragment key={r.claim_id}>
            <tr className={r.clearinghouse_status === "review" && r === review[0] ? "sel" : ""}>
              <td className="muted">{r.date_of_service}</td><td><b>{r.last_name}, {r.first_name}</b></td><td className="mono sm">{codes(r)}</td><td className="mono">${r.total_charges}</td>
              <td><span className={"pill " + (CLS[r.clearinghouse_status] ?? "")}>{r.clearinghouse_status}</span>
                {r.environment !== "production" && <div className="muted sm" title={r.coding_version ?? ""}>TEST claim: not sent to a payer</div>}</td>
              <td className="sm">{r.correction_reason && <div><b>Corrected:</b> {r.correction_reason}</div>}
                {r.waiting_for_confirmation?.length > 0 && <div className="warn">Waiting for the physician to confirm: {r.waiting_for_confirmation.join(", ")}</div>}
                {r.review_reasons?.map((x: string) => <div key={x}>{x}</div>)}
                <span className="muted">{r.ack_999 && <div>999: {r.ack_999}</div>}{r.ack_277ca && <div>277CA: {r.ack_277ca}</div>}
                  {r.paid_amount != null && <div>paid ${r.paid_amount}, patient owes ${r.patient_responsibility}</div>}
                  {r.denial_code && <div className="bad">denied {r.denial_code}</div>}{r.status_detail && <div>{r.status_detail}</div>}</span></td>
              <td style={{ textAlign: "right" }}><span className="row" style={{ justifyContent: "flex-end", gap: 6, flexWrap: "nowrap" }}>
                {r.clearinghouse_status === "review" && billing() && <>{role() !== "biller" && <a className="sm" href={link(`/visit?id=${r.encounter_id}`)}>Note</a>}<button className="primary mini" disabled={r.waiting_for_confirmation?.length > 0} onClick={() => act(r.claim_id, "approve")}>Approve and submit</button></>}
                {r.clearinghouse_status === "accepted" && billing() && <button className="mini" onClick={() => act(r.claim_id, "remit")}>Post 835</button>}
                {["rejected", "error"].includes(r.clearinghouse_status) && billing() && <button className="mini" title="Send the same claim again, after fixing something outside it such as the member ID" onClick={() => act(r.claim_id, "resubmit")}>Resend</button>}
                {CORRECTABLE.includes(r.clearinghouse_status) && billing() && <button className="mini" onClick={() => show(r.claim_id, true)}>Correct</button>}
                {role() === "provider" && r.waiting_for_confirmation?.length > 0 && <button className="primary mini" onClick={() => show(r.claim_id, true)}>Answer</button>}
                <button className="mini" onClick={() => show(r.claim_id, false)}>History</button></span></td>
            </tr>
            {open?.id === r.claim_id && <tr><td colSpan={7}><ClaimDetail key={r.claim_id + open!.edit} id={r.claim_id} edit={open!.edit} onClose={() => setOpen(null)}
              onDone={(text) => { setOpen(null); setMsg({ text, cls: "ok" }); setTab(0); load(); }} /></td></tr>}</Fragment>))}
        </tbody>
      </table>
      {shown.length === 0 && <p className="muted" style={{ padding: "12px 10px" }}>{rows.length ? "No claims in this list." : "No claims yet."}</p>}
    </Shell>
  );
}
