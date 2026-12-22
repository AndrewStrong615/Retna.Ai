// What was done today, per eye, read off the note's own procedure codes (the server records exactly this at Sign: backend/app/treatments.py),
// and the arithmetic of the treatment history. Facts only: nothing here says an injection is due, late or working.
import type { Code, Note } from "./model";

export type Detail = { code: string; eye: string; drug: string | null; lot: string | null };
export type Done = Detail & { name: string };
export type Given = { treatment_id: string; encounter_id: string | null; name: string; eye: string; drug: string | null; lot: string | null; done_on: string; note: string | null;
  source: string; recorded_by_name?: string; filled_at?: string | null; removed_at?: string | null; removed_by_name?: string; removed_reason?: string | null; va?: string | null; iop?: number | null };

const SURGERY = /^(6[5-8]\d{3}|0253T|0449T|0465T|0671T)$/, SIDES: Record<string, string[]> = { RT: ["OD"], LT: ["OS"], "50": ["OD", "OS"], E1: ["OS"], E2: ["OS"], E3: ["OD"], E4: ["OD"] };
export const NEEDS_DRUG = ["67028", "68200", "67515", "67500", "67027", "0465T"];
export const EYE_WORDS: Record<string, string> = { OD: "Right eye", OS: "Left eye", NA: "No eye recorded" };

type Src = Pick<Note, "billing" | "treatments">;
const eyesOf = (p: Code) => { const e = [...new Set(p.modifiers.flatMap((m) => SIDES[m] ?? []))].sort(); return e.length ? e : ["NA"]; };
function lines(n: Src): (Done & { at: number })[] {
  const left = [...(n.treatments ?? [])];                    // two lines alike take the first and the second answer, as the server does
  return n.billing.procedures.flatMap((p, at) => (SURGERY.test(p.code) ? eyesOf(p) : []).map((eye) => {
    const i = left.findIndex((d) => d.code === p.code && d.eye === eye), d = i < 0 ? null : left.splice(i, 1)[0];
    return { at, code: p.code, eye, name: p.description || p.code, drug: d?.drug ?? null, lot: d?.lot ?? null };
  }));
}
export const doneToday = (n: Src): Done[] => lines(n).map(({ at: _, ...r }) => r);
// The physician corrects the side of line i, or removes it (null). The drug belongs to the line: it moves with a corrected side, goes with a removed line,
// and never turns up on another one.
export function editProcedure<T extends Src>(n: T, i: number, modifiers: string[] | null): T {
  const old = lines(n), mine = old.filter((r) => r.at === i), p = n.billing.procedures[i];
  const moved: Done[] = modifiers && SURGERY.test(p.code) ? eyesOf({ ...p, modifiers }).map((eye, _, all) => {
    const d = mine.find((r) => r.eye === eye) ?? (mine.length === 1 && all.length === 1 ? mine[0] : null);
    return { code: p.code, eye, name: "", drug: d?.drug ?? null, lot: d?.lot ?? null };
  }) : [];
  return { ...n, treatments: details([...old.filter((r) => r.at < i), ...moved, ...old.filter((r) => r.at > i)]),
    billing: { ...n.billing, procedures: n.billing.procedures.flatMap((x, j) => (j !== i ? [x] : modifiers ? [{ ...x, modifiers }] : [])) } };
}
export const details = (rows: Done[]): Detail[] => rows.map(({ code, eye, drug, lot }) => ({ code, eye, drug: drug || null, lot: lot || null }));

// typed names count too ("Avastin injection"); an injection beside or behind the eye is another matter
export const isInjection = (t: { name: string }) => /inject/i.test(t.name) && !/subconj|sub-?\s?tenon|retrobulbar|peribulbar|periocular|lid|botox/i.test(t.name);
export const what = (t: Pick<Given, "name" | "drug">) => (t.drug ? (/^intravitreal injection$/i.test(t.name) ? t.drug : `${t.name}, ${t.drug}`) : isInjection(t) ? `${t.name}, drug not recorded` : t.name);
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
