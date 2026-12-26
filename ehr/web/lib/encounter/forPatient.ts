// "Chart, show the patient the pressure": what stands beside the large drawing, in words a patient reads (components/encounter/ForPatient.tsx). Pure (e2e/over_time_unit.mjs).
// `sure` = nothing in a newer signed note may have changed the goal. Their own numbers and days, and nothing else: no diagnosis, no drug, no word of a note, and never "better" or "worse". The doctor explains it.
import { height } from "./trend.ts";
import { arrange, type EyeData, type Measure, type Visit } from "./overTime.ts";

const LAST = 4, CODES: [RegExp, string][] = [[/^CF\b/i, "CF: counts fingers"], [/^HM\b/i, "HM: sees a hand moving"], [/^LP\b/i, "LP: sees light"], [/^NLP\b/i, "NLP: no light"]];
/** What was done, in one everyday word, by its name alone: a drug may belong to an operation. An operation with a laser in it is an operation, "trabeculoplasty" is none; what we cannot name is a treatment. */
export function word(name: string): string {
  const n = name.replace(/\b(?:after|following|status post|s\/p)\b.*$/i, "");
  return /vitrectomy|phaco|trabeculectomy|transplant|keratoplasty|buckl|femtosecond|cataract (?:surg|extract|remov|operat)/i.test(n) ? "Operation"
    : /laser|photocoag|iridotomy|capsulotomy|trabeculoplasty|\b(?:prp|slt|alt|lpi|yag)\b/i.test(n) ? "Laser" : /inject|intravitreal|sub-?tenon|retrobulbar/i.test(n) ? "Injection"
    : /surg|operation|extract|ectomy|shunt|stent|\bvalve|\btube|goniotomy|detachment/i.test(n) ? "Operation" : "Treatment";
}
/** With or without glasses: as it was measured last. The doctor's drawing takes the kind that was measured more often, and then the large number may be years old. */
const latest = (visits: Visit[]): "va_cc" | "va_sc" => { const v = visits.findLast((x) => x.va_cc || x.va_sc); return v && !(v.va_cc && height("va_cc", v.va_cc) !== null) && v.va_sc ? "va_sc" : "va_cc"; };
const spelled = (v: string) => v.replace(/ cc$/, " with glasses or contact lenses").replace(/ sc$/, " without glasses");
export function forPatient(data: EyeData, m: Measure, now: Visit | null, today: string, dates: (d: string) => string, beside: { data: EyeData; now: Visit | null } | null = null, sure = true) {
  const a = arrange(data, m, now, today, beside, latest), when = (x: { on: string; now: boolean }) => (x.now && x.on === today ? "today" : dates(x.on)), last = a.points.at(-1) ?? null, goal = m === "iop" && sure ? data.targets.at(-1)?.mmhg ?? null : null;
  // one goal, the one in force; set today, its line would have no length
  const at = goal === null ? undefined : a.steps.at(-1), line = at && { x: Math.min(at.x, 0.94), y: at.y! };
  const given: { what: string; eye: string; days: string[] }[] = [];
  for (const g of data.given) { const what = word(g.name), eye = g.no_eye ? ", eye not recorded" : "", row = given.find((x) => x.what === what && x.eye === eye); if (row) row.days.push(g.on); else given.push({ what, eye, days: [g.on] }); }
  // the technician measured something else than the note says: both numbers
  const first = Object.entries(now?.intake ?? {}).filter(([k]) => (m === "iop") === (k === "iop")).map(([k, v]) => ({ on: now!.on, now: true, v: v + (k === "va_cc" ? " cc" : k === "va_sc" ? " sc" : "") })), out = [...a.out, ...first];
  const shown = [...a.points.map((p) => p.v), ...out.slice(-LAST).map((x) => x.v)];
  return { a, line, newest: last && { v: last.v, when: when(last) }, goal, title: m === "iop" ? "Eye pressure" : `Vision, ${a.kind === "va_cc" ? "with glasses or contact lenses" : "without glasses"}`,
    given: given.map((g) => `${g.what}${g.days.length > 1 ? "s" : ""}${g.eye}: ${g.days.length > 1 ? `${g.days.length}, the last on ` : ""}${dates(g.days.reduce((x, y) => (y > x ? y : x)))}`),
    // measured, and without a place on the line: named, or the line's end would be taken for the newest
    out: [...out.slice(-LAST).map((x) => `${spelled(x.v)} (${when(x)})`), ...(out.length > LAST ? [`and ${out.length - LAST} earlier`] : [])], codes: m === "va" ? CODES.filter(([c]) => shown.some((v) => c.test(v))).map(([, t]) => t) : [], corrected: shown.some((v) => v.includes("*")) };
}
