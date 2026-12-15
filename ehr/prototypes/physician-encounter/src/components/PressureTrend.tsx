import { patientOf } from "../selectors";
import { EyeBadge, fmtDate, fmtShort } from "./common";
import type { State } from "../types";

/** IOP over time from the synthetic visits. Last point = today's technician values. Eyes differ by marker shape and
 *  line style as well as color, and the same numbers are in a table below for screen readers. */
export function PressureTrend({ s }: { s: State }) {
  const pts = patientOf(s).trend;
  const W = 340, H = 190, L = 34, R = 56, T = 14, B = 34;
  const all = pts.flatMap((p) => [p.od, p.os]);
  const lo = Math.floor(Math.min(...all) / 2) * 2 - 2, hi = Math.ceil(Math.max(...all) / 2) * 2 + 2;
  const t = pts.map((p) => Date.parse(p.date)), t0 = t[0], t1 = t[t.length - 1];
  const x = (i: number) => L + ((t[i] - t0) / (t1 - t0)) * (W - L - R);
  const y = (v: number) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
  const ticks: number[] = []; for (let v = lo; v <= hi; v += 4) ticks.push(v);
  const line = (k: "od" | "os") => pts.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p[k]).toFixed(1)}`).join(" ");
  const last = pts.length - 1;
  return (
    <div className="trend">
      <div className="legend"><span><EyeBadge eye="OD" short /> circle, solid line</span><span><EyeBadge eye="OS" short /> square, dashed line</span></div>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-labelledby="trend-t trend-d">
        <title id="trend-t">Intraocular pressure over time</title>
        <desc id="trend-d">{`IOP in mmHg for ${pts.length} visits. Today OD ${pts[last].od}, OS ${pts[last].os}. Previous visit OD ${pts[last - 1].od}, OS ${pts[last - 1].os}.`}</desc>
        {ticks.map((v) => <g key={v}><line x1={L} x2={W - R} y1={y(v)} y2={y(v)} stroke="#e3e9ef" /><text x={L - 6} y={y(v) + 4} textAnchor="end">{v}</text></g>)}
        <text x={4} y={10}>mmHg</text>
        <path d={line("od")} fill="none" stroke="#1d4ed8" strokeWidth="2" />
        <path d={line("os")} fill="none" stroke="#6d28d9" strokeWidth="2" strokeDasharray="5 3" />
        {pts.map((p, i) => <g key={p.date}>
          <circle cx={x(i)} cy={y(p.od)} r="4" fill="#1d4ed8" />
          <rect x={x(i) - 3.5} y={y(p.os) - 3.5} width="7" height="7" fill="#fff" stroke="#6d28d9" strokeWidth="2" />
          <text x={x(i)} y={H - 16} textAnchor={i === last ? "end" : i === 0 ? "start" : "middle"}>{fmtShort(p.date)}</text>
        </g>)}
        <text x={x(last) + 8} y={y(pts[last].od) + (pts[last].od === pts[last].os ? -6 : 4)} fontWeight="700" style={{ fill: "#1d4ed8" }}>OD {pts[last].od}</text>
        <text x={x(last) + 8} y={y(pts[last].os) + (pts[last].od === pts[last].os ? 12 : 4)} fontWeight="700" style={{ fill: "#6d28d9" }}>OS {pts[last].os}</text>
      </svg>
      <details><summary style={{ cursor: "pointer", minHeight: 32 }}>Data table</summary>
        <table><caption className="sr-only">IOP by visit, mmHg</caption>
          <thead><tr><th>Date</th><th>OD (right)</th><th>OS (left)</th></tr></thead>
          <tbody>{pts.map((p, i) => <tr key={p.date}><td>{fmtDate(p.date)}{i === last ? " (today)" : ""}</td><td>{p.od}</td><td>{p.os}</td></tr>)}</tbody>
        </table>
      </details>
    </div>
  );
}
