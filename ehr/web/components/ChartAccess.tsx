"use client";
// Who opened or changed this patient's chart (admin only; backend audit.chart_access). For a patient who asks, or when something looks wrong.
import { useState } from "react";
import { api, DEMO, errText } from "@/lib/api";
import { clock } from "@/lib/time";
import { TryAgain } from "@/components/TryAgain";

const WHAT: Record<string, string> = { patients: "details", encounters: "visit", clinical_findings: "exam", notes: "note", physician_drafts: "note draft",
  prescriptions: "prescription", billing_claims: "claim", second_claims: "claim to the second insurer", patient_payments: "payment", allergies: "allergies", medications: "medications", problems: "problems",
  chart_reviews: "lists gone through", eligibility_checks: "insurance check", prior_auths: "prior authorization", appointments: "appointment", recalls: "recall",
  tasks: "task", imaging_studies: "imaging", imaging_series: "imaging", imaging_instances: "images", imaging_reads: "image read",
  ambient_sessions: "recording", record_copies: "copy of the record", patient_statements: "statement", ambient_finalizations: "recording", ambient_identity_holds: "recording" };
const times = (n: number) => (n === 1 ? "once" : `${n} times`);

export function ChartAccess({ pid }: { pid: string }) {
  const [rows, setRows] = useState<any[] | null>(null);
  const [days, setDays] = useState(90);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const load = async (n: number) => {
    setDays(n); setBusy(true); setRows(null);
    try { setRows(await api(`/patients/${pid}/access?days=${n}`)); setErr(""); } catch (x) { setErr(errText(x)); }
    setBusy(false);
  };
  return (
    <div data-testid="chart-access">
      <h3>Who opened this chart</h3>
      {DEMO ? <p className="muted sm">The demo keeps no record of who looked at what. The real system logs every view and change.</p> : <>
        <label className="sm">Show <select value={days} disabled={busy} onChange={(e) => load(Number(e.target.value))}>
          <option value={7}>the last 7 days</option><option value={90}>the last 90 days</option><option value={2200}>the last 6 years</option></select></label>{" "}
        {!rows && !err && <button className="mini" disabled={busy} onClick={() => load(days)}>{busy ? "Looking..." : "Show"}</button>}
        <TryAgain what="The list could not be loaded." err={err} again={() => load(days)} />
        {rows?.length === 0 && <p className="muted sm">Nobody in this time.</p>}
        {rows?.map((r) => {
          const opened = Number(r.opened), shown = Number(r.shown), listed = Number(r.listed), unknown = Number(r.unknown);
          const did = [...new Set((r.changed as string[]).map((t) => WHAT[t] ?? t))];
          return <div key={r.day + (r.user_id ?? "")} className="kv2">
            <span style={{ whiteSpace: "nowrap" }}>{r.day}<span className="muted sm" style={{ display: "block" }}>{clock(r.first_at)}{clock(r.last_at) !== clock(r.first_at) && ` to ${clock(r.last_at)}`}</span></span>
            <span><b>{r.full_name ?? "The system itself"}</b>{r.role && <span className="muted"> · {r.role}</span>}
              <span className="sm" style={{ display: "block" }}>{[opened > 0 && `opened ${times(opened)}`, did.length > 0 && `changed: ${did.join(", ")}`,
                shown > 0 && `had it on a screen that loaded it by itself ${times(shown)}`, listed > 0 && `saw the name on a list ${times(listed)}`, unknown > 0 && `viewed ${times(unknown)} (older entry: opened or on a list is not known)`].filter(Boolean).join(" · ")}</span></span>
          </div>;
        })}
        {rows && rows.length > 0 && <p className="muted sm">Counted by the minute. A screen left open is logged again every half hour.</p>}
      </>}
    </div>
  );
}
