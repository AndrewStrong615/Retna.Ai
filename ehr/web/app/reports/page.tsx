"use client";
// Measured, not assumed (brief section 24): physician time per signed visit, review items, claims automation.
import { useEffect, useState } from "react";
import { api, errText } from "@/lib/api";
import { Shell } from "@/components/Shell";

const pct = (x: number | null | undefined) => (x == null ? "–" : `${Math.round(Number(x) * 100)}%`);
export default function Reports() {
  const [m, setM] = useState<any>(null);
  const [err, setErr] = useState("");
  useEffect(() => void api("/reports/metrics").then(setM).catch((x) => setErr(errText(x))), []);
  if (!m) return <Shell title="Reports">{err ? <p className="bad">{err}</p> : <p className="muted">Loading...</p>}</Shell>;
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
  return (
    <Shell title="Reports">
      <div className="grid">{tiles.map(([k, val, sub]) => <div key={k} className="card"><div className="muted">{k}</div><div style={{ fontSize: 28, fontWeight: 700 }}>{val}</div><div className="src" style={{ margin: 0 }}>{sub}</div></div>)}</div>
      <div className="card"><h2>Claims by status</h2>
        {m.claims_by_status.map((c: any) => <div key={c.status} className="item">{c.status}: {c.n}</div>)}</div>
      {m.telemetry_medians && <div className="card"><h2>Per-visit timing (medians, measured in the browser)</h2>
        {Object.entries(m.telemetry_medians).map(([k, x]) => <div key={k} className="item">{k.replace(/_/g, " ")}: {x == null ? "not measured" : Math.round(Number(x))}</div>)}</div>}
      <p className="muted">Durations and counts only; no patient information is used in these numbers. These are measurements from real use,
        not a claim: the under-60-second goal is met only if real visits show it.</p>
    </Shell>
  );
}
