"use client";
// Measured, not assumed (brief section 24): physician time per signed visit, review items, claims automation.
import { useEffect, useState } from "react";
import { api, errText } from "@/lib/api";
import { Shell } from "@/components/Shell";
import { TryAgain } from "@/components/TryAgain";

const pct = (x: number | null | undefined) => (x == null ? "–" : `${Math.round(Number(x) * 100)}%`);
export default function Reports() {
  const [m, setM] = useState<any>(null);
  const [err, setErr] = useState("");
  const load = () => api("/reports/metrics").then(setM).catch((x) => setErr(errText(x)));
  useEffect(() => void load(), []);
  if (!m) return <Shell title="Reports">{!err && <p className="muted">Loading...</p>}<TryAgain what="The reports could not be loaded." err={err} again={load} /></Shell>;
  const v = m.visits;
  const tiles: [string, string, string][] = [
    ["Signed visits", String(v.signed), `last ${m.days} days`],
    ["Median active physician time", v.median_seconds == null ? "–" : `${Math.round(v.median_seconds)} s`, `${v.timed} timed visits (touching/typing; dictation counted apart)`],
    ["Under 60 seconds", pct(v.share_under_60s), "target: routine visits"],
    ["Fields changed per note", v.mean_edits == null ? "–" : Number(v.mean_edits).toFixed(1), "physician corrections"],
    ["Notes with review items", pct(v.share_with_review_items), "uncertain / conflicting dictation"],
    ["Technician data reused", pct(m.visits_with_technician_data), "VA/IOP entered once, shown to the physician"],
    ["Claims with no manual touch", pct(m.claims_without_manual_touch), "passed every check, clinic policy allows"],
  ];
  const maxC = Math.max(1, ...m.claims_by_status.map((c: any) => Number(c.n)));
  const tel = Object.entries(m.telemetry_medians ?? {}) as [string, any][];
  const maxT = Math.max(1, ...tel.map(([, x]) => Number(x) || 0));
  const bar = (label: string, val: string, share: number) => (
    <div key={label} style={{ marginBottom: 10 }}><div style={{ display: "flex", justifyContent: "space-between", fontSize: 12.5, marginBottom: 4 }}><span>{label}</span><span className="mono">{val}</span></div>
      <div className="bar"><i style={{ width: `${Math.round(share * 100)}%` }} /></div></div>);
  return (
    <Shell crumb={<b>Reports</b>} right={<span className="chipl">last {m.days} days</span>}>
      <div className="ph"><div><h1>How the clinic is running</h1><div className="sub">Measured in the browser and on the server · last {m.days} days</div></div></div>
      <div className="stats">{tiles.map(([k, val, sub]) => <div key={k} className="stat"><span>{k}</span><b>{val}</b><small>{sub}</small></div>)}</div>
      <div className="grid2c">
        <div className="box"><h3>Claims by status <span className="r">count</span></h3>
          {m.claims_by_status.length ? m.claims_by_status.map((c: any) => bar(c.status, String(c.n), Number(c.n) / maxC)) : <p className="muted" style={{ margin: 0 }}>No claims yet.</p>}</div>
        <div className="box"><h3>Per-visit timing <span className="r">medians, measured in the browser</span></h3>
          {tel.length ? tel.map(([k, x]) => bar(k.replace(/_/g, " "), x == null ? "not measured" : String(Math.round(Number(x))), (Number(x) || 0) / maxT)) : <p className="muted" style={{ margin: 0 }}>Not measured yet.</p>}</div>
      </div>
      <p className="muted" style={{ marginTop: 18 }}>Durations and counts only; no patient information is used in these numbers. These are measurements from real use,
        not a claim: the under-60-second goal is met only if real visits show it.</p>
    </Shell>
  );
}
