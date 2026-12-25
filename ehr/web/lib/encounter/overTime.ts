// One eye over the years, arranged for the eye (components/encounter/OverTime.tsx; the rows come from backend/app/over_time.py). Pure (e2e/over_time_unit.mjs).
// True to scale in time. It arranges and judges nothing: a visit that did not measure is a gap in the table, and nothing says that a drop "worked".
import { height } from "./trend.ts";

/** `intake` = the technician's number, when today's note has another one. */
export type Visit = { on: string; visit: string; iop: string | null; va_cc: string | null; va_sc: string | null; corrected: boolean; intake?: Partial<Record<Kind, string>> };
export type Kind = "iop" | "va_cc" | "va_sc";
export type Measured = { on: string; iop: string; corrected: boolean };
export type Line = { since: string; until: string | null; sig: string | null; why: string | null; known: boolean };
export type Drop = { name: string; kind: "pressure" | "steroid"; since: string; until: string | null; why: string | null; lines: Line[]; known: boolean; no_eye: boolean; tablet: boolean; before: Measured | null; then: Measured[] };
export type Given = { on: string; name: string; drug: string | null; no_eye: boolean; days: number | null };
export type EyeData = { visits: Visit[]; drops: Drop[]; given: Given[]; targets: { on: string; mmhg: number | null }[] };
export type Over = { OD: EyeData; OS: EyeData; today: string };
export type Measure = "iop" | "va";
export type Point = { x: number; y: number; v: string; on: string; corrected: boolean; now: boolean; label: boolean };
export type Row = { on: string; now: boolean; iop: string | null; va: string[]; corrected: boolean; what: string[] };

const day = (d: string) => Date.UTC(+d.slice(0, 4), +d.slice(5, 7) - 1, +d.slice(8, 10)) / 864e5;
const blank = (v: unknown) => v == null || String(v).trim() === "";
const star = (m: { corrected: boolean }) => (m.corrected ? "*" : "");
const place = (v: unknown): number | null => (/^\d{1,2}(\.\d)?$/.test(String(v ?? "").trim()) ? Number(v) : null);
/** The numbers of the visit that is open, which stand in no signed note yet: what today's note says wins over what the technician measured, and both are named. */
export function todays(findings: Record<string, unknown> | null | undefined, noted: Record<string, unknown> | null | undefined, eye: "OD" | "OS", on: string, visit: string): Visit | null {
  const v: Visit = { on, visit, iop: null, va_cc: null, va_sc: null, corrected: false }, text = (f: Record<string, unknown> | null | undefined, k: Kind) => { const x = f?.[`${k}_${eye.toLowerCase()}`]; return blank(x) ? null : String(x).trim(); };
  for (const k of ["iop", "va_cc", "va_sc"] as const) { const mine = text(noted, k), first = text(findings, k); v[k] = mine ?? first; if (mine && first && mine !== first) v.intake = { ...v.intake, [k]: first }; }
  return v.iop || v.va_cc || v.va_sc ? v : null;
}
const all = (data: EyeData, now: Visit | null): Visit[] => (now ? [...data.visits.filter((v) => v.on <= now.on), now, ...data.visits.filter((v) => v.on > now.on)] : data.visits);
/** With or without correction are never one line: the kind that was measured more often is drawn, the other one stands in the table. */
export const kindOf = (visits: Visit[]): "va_cc" | "va_sc" => { const n = (k: "va_cc" | "va_sc") => visits.filter((v) => height(k, v[k]) !== null).length; return n("va_sc") > n("va_cc") ? "va_sc" : "va_cc"; };
/** The pressure of this visit belongs to the drops that were on the list on its day, in its place among the others. */
export function withVisit(d: Drop, now: Visit | null): Drop {
  if (!now || place(now.iop) === null || now.on < d.since || (d.until && now.on > d.until)) return d;
  const m = { on: now.on, iop: now.iop!, corrected: false };
  return now.on === d.since && d.known ? { ...d, before: m } : { ...d, then: [...d.then.filter((x) => x.on <= m.on), m, ...d.then.filter((x) => x.on > m.on)] };
}
/** "24 that day, then 18, 17 … 16": the numbers of the days it stood on the list, no word about why. */
export function pressures(d: Drop, dates: (d: string) => string): string {
  const then = d.then.length > 4 ? [...d.then.slice(0, 3).map((m) => m.iop + star(m)), `… ${d.then.at(-1)!.iop}${star(d.then.at(-1)!)}`] : d.then.map((m) => m.iop + star(m));
  const first = d.before && `${d.before.iop}${star(d.before)} ${d.before.on === d.since ? "that day" : `before (${dates(d.before.on)})`}`, none = d.until ? "not measured again while it was listed" : "not measured since";
  return [first, then.length ? `${first ? "then" : d.until ? "measured while it was listed:" : "measured since:"} ${then.join(", ").replace(", …", " …")}` : none].filter(Boolean).join(", ");
}
export const dropName = (d: Drop) => d.name + (d.kind === "steroid" ? ` (steroid${d.tablet ? " tablet" : ""})` : d.tablet ? " (tablet)" : "") + (d.no_eye ? ", no eye named" : "");

const measured = (data: EyeData, now: Visit | null, m: Measure) => {
  const visits = all(data, now), key: Kind = m === "iop" ? "iop" : kindOf(visits), h = (v: Visit) => (m === "iop" ? place(v.iop) : height(key, v[key]));
  const other = m === "iop" ? [] : ([key === "va_cc" ? "va_sc" : "va_cc"] as Kind[]);
  return { key, seen: visits.map((v) => ({ v, h: h(v) })).filter((x): x is { v: Visit; h: number } => x.h !== null),
    // measured, and with no place on this line: said under the drawing, or its end would be taken for the newest
    out: visits.filter((v) => h(v) === null).flatMap((v) => [key, ...other].flatMap((k) => (v[k] ? [{ on: v.on, now: v === now, v: `${v[k]}${star(v)}${k === "iop" ? "" : k === "va_cc" ? " cc" : " sc"}` }] : []))) };
};
/** `beside` = the other eye, when both are drawn: then both have the same years and the same numbers at the side, else the calmer eye looks like the other one. */
export function arrange(data: EyeData, m: Measure, now: Visit | null, today: string, beside: { data: EyeData; now: Visit | null } | null = null) {
  const { key, seen, out } = measured(data, now, m), other = beside && measured(beside.data, beside.now, m).seen, sides = beside ? [data, beside.data] : [data], every = [...seen, ...(other ?? [])];
  // only what can be placed on the drawing decides how long it is: pressures or visions, treatments, and the days a drop was listed on
  const drops = m === "iop" ? data.drops.map((d) => withVisit(d, now)) : [], starts = [...every.map((x) => x.v.on), ...sides.flatMap((s) => [...s.given.map((g) => g.on), ...(m === "iop" ? s.drops.map((d) => d.since) : [])])];
  const from = starts.length ? day(starts.reduce((a, b) => (b < a ? b : a))) : day(today), to = Math.max(day(today), ...starts.map(day)), span = Math.max(1, to - from), X = (d: string) => (day(d) - from) / span;
  const target = m === "iop" ? data.targets : [], hs = [...every.map((x) => x.h), ...(m === "iop" ? sides.flatMap((s) => s.targets) : []).flatMap((t) => (t.mmhg ? [t.mmhg] : []))];
  const low = m === "iop" ? Math.max(0, Math.floor((Math.min(...hs, 15) - 1) / 5) * 5) : Math.min(...hs, -1) - 0.05, high = m === "iop" ? Math.ceil((Math.max(...hs, 20) + 1) / 5) * 5 : Math.max(...hs, 0) + 0.05, Y = (h: number) => (high - h) / (high - low);
  const grid = m === "iop" ? Array.from({ length: Math.round((high - low) / 5) + 1 }, (_, i) => low + i * 5).filter((g) => high - low <= 25 || g % 10 === 0).map((g) => ({ y: Y(g), t: String(g) }))
    : ["20/20", "20/40", "20/100", "20/200", "CF", "HM", "LP", "NLP"].map((t) => ({ t, h: height("va_cc", t)! })).filter((g) => g.h <= high && g.h >= low).map((g) => ({ y: Y(g.h), t: g.t }));
  const points: Point[] = seen.map(({ v, h }) => ({ x: X(v.on), y: Y(h), v: v[key] + star(v), on: v.on, corrected: v.corrected, now: v === now, label: false }));
  // numbers that would lie on each other are left out, the ones that matter are placed first: the newest, the highest, the lowest, the first, then the rest from the newest back. All of them stand in the table.
  const by = seen.map((_, i) => i).reverse(), peak = (sign: number) => by.reduce((a, b) => (sign * (seen[b].h - seen[a].h) > 0 ? b : a), by[0] ?? 0), wide = (p: Point) => 0.02 + p.v.length * 0.022, shown: Point[] = [];
  for (const i of new Set([...by.slice(0, 1), ...(seen.length ? [peak(1), peak(-1), 0] : []), ...by])) { const p = points[i]; if (!shown.some((q) => Math.abs(q.x - p.x) < (wide(p) + wide(q)) / 2 && Math.abs(q.y - p.y) < 0.12)) { p.label = true; shown.push(p); } }
  const steps = target.map((t, i) => ({ x: Math.max(0, X(t.on)), to: i + 1 < target.length ? X(target[i + 1].on) : 1, y: t.mmhg ? Y(t.mmhg) : null, mmhg: t.mmhg, on: t.on })).filter((t) => t.y !== null && t.to >= 0 && t.x <= 1);
  const lanes = drops.map((d) => ({ d, x: Math.max(0, X(d.since)), to: d.until ? X(d.until) : 1 }));
  // one line for one drug given in one way: an injection into the eye and one beside it are two
  const ways = [...new Set(data.given.map((g) => JSON.stringify([g.drug, g.name, g.no_eye])))], given = ways.map((w) => { const g = data.given.filter((x) => JSON.stringify([x.drug, x.name, x.no_eye]) === w); return { name: (g[0].drug ?? g[0].name) + (g[0].no_eye ? " (eye not recorded)" : ""), kind: g[0].drug ? g[0].name : "", at: g.map((x) => ({ x: X(x.on), on: x.on })) }; });
  const y0 = new Date(from * 864e5).getUTCFullYear(), years = Array.from({ length: Number(today.slice(0, 4)) - y0 }, (_, i) => y0 + 1 + i).map((y) => ({ y, x: X(`${y}-01-01`) })).filter((t) => t.x >= 0 && t.x < 0.98), apart = Math.ceil(years.length / 8);
  return { points, out, grid, steps, lanes, given, kind: key, years: years.filter((_, i) => (years.length - 1 - i) % apart === 0), from: new Date(from * 864e5).toISOString().slice(0, 10) };
}

/** The same in words, the newest day first: what was measured and what was done on it. */
export function table(data: EyeData, now: Visit | null): Row[] {
  const rows = new Map<string, Row>(), at = (on: string) => { if (!rows.has(on)) rows.set(on, { on, now: false, iop: null, va: [], corrected: false, what: [] }); return rows.get(on)!; };
  for (const v of all(data, now)) {
    const r = at(v.on), say = (k: Kind, unit = "") => v[k] && `${v[k]}${star(v)}${unit}${v.intake?.[k] ? ` in today's note, ${v.intake[k]} at the intake` : ""}`;
    r.iop = [r.iop, say("iop")].filter(Boolean).join(", then ") || null; r.va.push(...[say("va_cc", " cc"), say("va_sc", " sc")].filter((x): x is string => !!x)); r.corrected ||= v.corrected; r.now ||= v === now;
  }
  for (const d of data.drops) for (const l of d.lines) {      // each line with its own directions and reason, also when the drawing has one bar for them
    at(l.since).what.push(`${l.known ? "On the list" : "Brought from the old system"}: ${dropName(d)}${l.sig ? `, ${l.sig}` : ""}`);
    if (l.until) at(l.until).what.push(`Off the list: ${dropName(d)}${l.sig && d.lines.length > 1 ? `, ${l.sig}` : ""}${l.why ? ` (${l.why})` : ""}`);
  }
  for (const g of data.given) at(g.on).what.push(`${g.name}${g.drug ? `: ${g.drug}` : ""}${g.no_eye ? ", eye not recorded" : ""}${g.days ? `, ${g.days} days after the one before` : ""}`);
  for (const t of data.targets) at(t.on).what.push(t.mmhg ? `Target pressure set: ${t.mmhg}` : "Target pressure taken away");
  return [...rows.values()].map((r) => ({ ...r, what: [...new Set(r.what)] })).sort((a, b) => b.on.localeCompare(a.on));
}
