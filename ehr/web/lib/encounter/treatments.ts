// What was done today, per eye, read off the note's own procedure codes (the server records exactly this at Sign: backend/app/treatments.py),
// and the arithmetic of the treatment history. Facts only: nothing here says an injection is due, late or working.
import type { Code, Note } from "./model";

export type Detail = { code: string; eye: string; drug: string | null; lot: string | null };
export type Done = Detail & { name: string };
export type Given = { treatment_id: string; encounter_id: string | null; name: string; eye: string; drug: string | null; lot: string | null; done_on: string; note: string | null;
  source: string; recorded_by_name?: string; filled_at?: string | null; removed_at?: string | null; removed_by_name?: string; removed_reason?: string | null; va?: string | null; iop?: number | null };

const SURGERY = /^(6[5-8]\d{3}|0\d{3}T)$/, SIDES: Record<string, string[]> = { RT: ["OD"], LT: ["OS"], "50": ["OD", "OS"] };
export const NEEDS_DRUG = ["67028", "68200", "67515"];
export const EYE_WORDS: Record<string, string> = { OD: "Right eye", OS: "Left eye", NA: "No eye recorded" };

export function doneToday(n: Pick<Note, "billing" | "treatments">): Done[] {
  const lines: [Code, string][] = n.billing.procedures.filter((p) => SURGERY.test(p.code))
    .flatMap((p) => (SIDES[p.modifiers.find((m) => SIDES[m]) ?? ""] ?? ["NA"]).map((eye): [Code, string] => [p, eye]));
  return lines.map(([p, eye]) => {
    const mine = (n.treatments ?? []).filter((d) => d.code === p.code);
    // the side was corrected: the one injection of the note keeps its drug
    const d = mine.find((x) => x.eye === eye) ?? (mine.length === 1 && lines.filter(([q]) => q.code === p.code).length === 1 ? mine[0] : null);
    return { code: p.code, eye, name: p.description || p.code, drug: d?.drug ?? null, lot: d?.lot ?? null };
  });
}
export const details = (rows: Done[]): Detail[] => rows.map(({ code, eye, drug, lot }) => ({ code, eye, drug: drug || null, lot: lot || null }));

export const isInjection = (t: { name: string }) => /^intravitreal injection/i.test(t.name);
export const what = (t: Pick<Given, "name" | "drug">) => (t.drug ? (isInjection(t) ? t.drug : `${t.name}, ${t.drug}`) : isInjection(t) ? `${t.name}, drug not recorded` : t.name);
const at = (d: string) => Date.UTC(+d.slice(0, 4), +d.slice(5, 7) - 1, +d.slice(8, 10));
export const daysBetween = (a: string, b: string) => Math.round((at(b) - at(a)) / 864e5);
export function span(days: number): string {
  const s = (n: number, w: string) => `${n} ${w}${n === 1 ? "" : "s"}`;
  if (days < 14) return s(days, "day");
  if (days > 364) return `${(days / 365.25).toFixed(1)} years`;
  return s(Math.floor(days / 7), "week") + (days % 7 ? ` ${s(days % 7, "day")}` : "");
}
// Per eye, newest first, as it stood at a visit: what that visit itself did, and anything later, is not history for it.
export function byEye(rows: Given[] | undefined, visit?: { encounter_id: string; date_of_service: string }) {
  const past = (rows ?? []).filter((t) => !t.removed_at && (!visit || (t.encounter_id !== visit.encounter_id && t.done_on <= visit.date_of_service)));
  return ["OD", "OS", "NA"].map((eye) => ({ eye, rows: past.filter((t) => t.eye === eye) })).filter((g) => g.rows.length);
}
