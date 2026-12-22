// The small line under each measurement of the visit page: that eye's values at the last signed visits, then this visit's (components/encounter/Trend.tsx).
// Pure, no imports (e2e/trend_unit.mjs). It arranges what is on file and judges nothing: an eye that was not measured is a gap, never a zero and never joined over.
export type Past = { encounter_id: string; date_of_service: string; amended?: boolean } & Record<string, unknown>;
export type Point = { x: number; y: number; v: string; date: string; amended: boolean; now: boolean };
export type Line = { runs: Point[][]; marks: number[]; first: Point; last: Point | null; far: Point[]; all: { date: string; v: string | null; amended: boolean; now: boolean }[] };

const day = (d: string) => Date.UTC(+d.slice(0, 4), +d.slice(5, 7) - 1, +d.slice(8, 10)) / 864e5;
// Where a vision stands on the drawing: logMAR, letters counted; counting fingers and below by convention, only to keep the order. The value itself is always shown as written.
const LOW: Record<string, number> = { CF: 1.9, HM: 2.3, LP: 2.7, NLP: 3 };   // 20/00 or 20/05 is a slip of the finger: no height
export function height(key: string, v: unknown): number | null {
  const s = String(v ?? "").trim();
  if (key.startsWith("iop")) return /^\d+(\.\d+)?$/.test(s) ? Number(s) : null;
  const m = /^20\/([1-9]\d{1,2})(?: ([+-]\d))?$/.exec(s), low = LOW[s.split(" ")[0]];
  return m ? -(Math.log10(+m[1] / 20) - 0.02 * Number(m[2] ?? 0)) : low === undefined ? null : -low;   // up = sees better
}
// The least a full height stands for, so +1 mmHg looks like +1 and not like a steep rise: 10 mmHg, five lines of the chart.
const SPAN = (key: string) => (key.startsWith("iop") ? 10 : 0.5), NEWS = (key: string) => (key.startsWith("iop") ? 2 : 0.1);

// `past` is newest first, as the server sends it (context.trend: only visits before this one). A line needs three values. All lines share one time axis.
export function trends(keys: string[], past: Past[], visit: Past, treated: (key: string) => { done_on: string; encounter_id: string | null }[]): { since: string; lines: Record<string, Line> } | null {
  const rows = [...past].reverse().concat(visit), value = (k: string) => rows.map((r) => height(k, r[k]));
  const enough = (k: string) => value(k).filter((y) => y !== null).length >= 3;
  // One line for vision, or two nearly equal ones would stand side by side: with correction, unless only the other was measured today.
  const other = (k: string) => k.replace(/^va_(sc|cc)/, (_, c) => (c === "sc" ? "va_cc" : "va_sc")), today = (k: string) => height(k, visit[k]) !== null;
  const better = (k: string) => { const o = other(k); return o === k || !keys.includes(o) || !enough(o) || (today(k) === today(o) ? k.startsWith("va_cc") : today(k)); };
  const drawn = keys.filter((k) => enough(k) && better(k));
  if (!drawn.length) return null;
  const from = Math.min(...drawn.map((k) => value(k).findIndex((y) => y !== null))), seen = rows.slice(from), days = seen.map((r) => day(r.date_of_service));
  // to scale in time, except that two visits close together keep a tenth of the width between them: a pressure one day after surgery must stay visible
  const total = Math.max(1, days[days.length - 1] - days[0]), gaps = days.slice(1).map((d, i) => Math.max((d - days[i]) / total, 0.1)), sum = gaps.reduce((a, b) => a + b, 0);
  const xs = [0]; gaps.forEach((g) => xs.push(xs[xs.length - 1] + g / sum));
  const at = (t: { done_on: string; encounter_id: string | null }) => {
    const own = seen.findIndex((r) => r.encounter_id === t.encounter_id), d = day(t.done_on), i = days.findIndex((x) => x >= d);
    return own >= 0 ? xs[own] : i < 0 ? 1 : days[i] === d ? xs[i] : i === 0 ? null : xs[i - 1] + ((xs[i] - xs[i - 1]) * (d - days[i - 1])) / (days[i] - days[i - 1]);
  };
  const lines = Object.fromEntries(drawn.map((k): [string, Line] => {
    const hs = value(k).slice(from), real = hs.filter((h): h is number => h !== null), low = Math.min(...real), high = Math.max(...real), span = Math.max(high - low, SPAN(k)), top = (low + high + span) / 2;
    const pts = seen.map((r, i): Point | null => (hs[i] === null ? null : { x: xs[i], y: (top - hs[i]!) / span, v: String(r[k]), date: r.date_of_service, amended: !!r.amended, now: i === seen.length - 1 }));
    const runs: Point[][] = []; pts.forEach((p, i) => { if (p) { if (pts[i - 1]) runs[runs.length - 1].push(p); else runs.push([p]); } });
    // The numbers the card prints: the first value, this visit's and the one it is compared with (from the last three visits, Header.tsx), or the last one when this visit has none.
    // The highest and the lowest of the others get their number too when they went well past all of these.
    const flat = runs.flat(), end = flat[flat.length - 1], near = pts.slice(-4, -1).filter((p) => p !== null).pop(), shown = [flat[0], end, ...(end.now && near ? [near] : [])], ys = shown.map((p) => p.y);
    const up = flat.reduce((a, b) => (b.y < a.y ? b : a)), down = flat.reduce((a, b) => (b.y > a.y ? b : a)), far = [...((Math.min(...ys) - up.y) * span > NEWS(k) + 1e-9 ? [up] : []), ...((down.y - Math.max(...ys)) * span > NEWS(k) + 1e-9 ? [down] : [])];
    return [k, { runs, first: flat[0], last: end.now ? null : end, far, marks: [...new Set(treated(k).map(at).filter((x): x is number => x !== null && x >= flat[0].x))],
      all: seen.map((r) => ({ date: r.date_of_service, v: r[k] == null || r[k] === "" ? null : String(r[k]), amended: !!r.amended, now: r === visit })) }];
  }));
  return { since: seen[0].date_of_service, lines };
}
