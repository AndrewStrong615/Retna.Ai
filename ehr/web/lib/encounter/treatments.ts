// What was done today, per eye, read off the note's own procedure codes (the server records exactly this at Sign: backend/app/treatments.py),
// and the arithmetic of the treatment history. Facts only: nothing here says an injection is due, late or working.
import type { Code, Note } from "./model";

export type Detail = { code: string; eye: string; drug: string | null; lot: string | null };
export type Done = Detail & { name: string };
export type Given = { treatment_id: string; encounter_id: string | null; code: string | null; name: string; eye: string; drug: string | null; lot: string | null; done_on: string; note: string | null;
  source: string; recorded_by_name?: string; filled_at?: string | null; removed_at?: string | null; removed_by_name?: string; removed_reason?: string | null; va?: string | null; iop?: number | null };

const SURGERY = /^(6[5-8]\d{3}|0253T|0449T|0465T|0671T)$/, SIDES: Record<string, string[]> = { RT: ["OD"], LT: ["OS"], "50": ["OD", "OS"], E1: ["OS"], E2: ["OS"], E3: ["OD"], E4: ["OD"] };
export const NEEDS_DRUG = ["67028", "68200", "67515", "67516", "67500", "67027", "0465T"];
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
// The physician changes the side of line i, or removes it (null): an eye that is no longer on the line loses its drug, so it can never turn up again for
// another eye or another line.
export function editProcedure<T extends Src>(n: T, i: number, modifiers: string[] | null): T {
  const p = n.billing.procedures[i], keep = modifiers ? eyesOf({ ...p, modifiers }) : [];
  const old = lines(n).map((r) => (r.at === i && r.eye === "NA" && keep.length === 1 ? { ...r, eye: keep[0] } : r));   // no eye was named before: what was typed stays
  return { ...n, treatments: details(old.filter((r) => r.at !== i || keep.includes(r.eye))),
    billing: { ...n.billing, procedures: n.billing.procedures.flatMap((x, j) => (j !== i ? [x] : modifiers ? [{ ...x, modifiers }] : [])) } };
}
export const details = (rows: Done[]): Detail[] => rows.map(({ code, eye, drug, lot }) => ({ code, eye, drug: drug || null, lot: lot || null }));

// What the drug check needs of a note besides its prescriptions (backend/app/drug_check.py), and what the confirmation of a warning was about: that
// drug and its eye, not the lot number and not what else was given. Warnings about drugs given today are named "cds:...:given:<drug>#1:...". The server compares the rest.
export const givenToday = (n: Src) => ({ procedures: n.billing.procedures, treatments: details(doneToday(n)), diagnoses: n.billing.icd10_codes });
export const warnsOf = (id: string, drug: string | null) => !!drug && id.includes(`:given:${drug.toLowerCase().trim().slice(0, 40)}#`);
export const warnedAbout = (n: Note, id: string) => JSON.stringify(id.includes(":given:") ? doneToday(n).filter((r) => warnsOf(id, r.drug)).map((r) => [r.code, r.eye, r.drug]) : n.medications);

// Which procedures (by position) still need their drug, and the answers to offer: every drug the dictation named, then the one this eye got last time.
// Offered only, never chosen: "she was given Avastin before" names a drug that was not given today.
// What counts as naming a drug (the server's rule, backend/app/treatments.py _said): "unknown" or "not sure" is no answer.
export const drugSaid = (v: string): string | null => /^[^\p{L}\p{N}]*(unknown( drug)?|not (known|recorded|said|sure|given|documented)|unsure|unclear|same|(don['’]?t|do not) (know|remember|recall)|can(['’]?t|not) (remember|recall)|none( given)?|no drug|nil|tbd|n[/.]?a)?[^\p{L}\p{N}]*$/iu.test(v) ? null : v.trim();
export const drugsOpen = (rows: Done[]): number[] => rows.flatMap((r, i) => (NEEDS_DRUG.includes(r.code) && !r.drug ? [i] : []));
export type Quote = { text: string; drugs: { drug: string; eyes: string[]; past: boolean; given?: boolean }[] };   // a dictated sentence that names a drug (backend treatments.drug_quotes)
// The order only: a drug that was stopped, or given to the other eye, stands after the others. Every drug that was named stays a button, and the sentences are shown above them.
const later = (drug: string, eye: string, quotes: Quote[]) => Math.min(9, ...quotes.flatMap((q) => q.drugs.filter((d) => d.drug === drug)
  .map((d) => (d.past ? 4 : 0) + (d.eyes.length && !d.eyes.includes(eye) ? 2 : 0) + (d.given || /\btoday\b/i.test(q.text) ? 0 : 1))));
export function drugOffers(r: Done, heard: string[] | undefined, past: Given[] | undefined, quotes: Quote[] = []): { drug: string; last?: string }[] {
  const said = [...(heard ?? [])].sort((a, b) => later(a, r.eye, quotes) - later(b, r.eye, quotes)), last = past?.find((t) => t.eye === r.eye && t.drug && isInjection(t));
  return [...said.map((drug) => ({ drug })), ...(last && !said.includes(last.drug!) ? [{ drug: last.drug!, last: last.done_on }] : [])];
}

// Typed names count too ("Avastin injection"). An injection beside or behind the eye is another matter, and so are a lens implant and a stent.
export const isInjection = (t: { name: string }) => /inject|(intravitreal|ozurdex|iluvien|yutiq|susvimo|dexamethasone|fluocinolone).*implant/i.test(t.name) && !/subconj|sub-?\s?tenon|retrobulbar|peribulbar|periocular|lid|botox/i.test(t.name);
export const drugMissing = (t: { name: string; code?: string | null; drug: string | null }) => !t.drug && (NEEDS_DRUG.includes(t.code ?? "") || /inject/i.test(t.name));
export const what = (t: Pick<Given, "name" | "code" | "drug">) => (t.drug ? (/^intravitreal injection$/i.test(t.name) ? t.drug : `${t.name}, ${t.drug}`) : drugMissing(t) ? `${t.name}, drug not recorded` : t.name);
const at = (d: string) => Date.UTC(+d.slice(0, 4), +d.slice(5, 7) - 1, +d.slice(8, 10));
export const daysBetween = (a: string, b: string) => Math.round((at(b) - at(a)) / 864e5);
export function span(days: number): string {
  const s = (n: number, w: string) => `${n} ${w}${n === 1 ? "" : "s"}`;
  if (days < 14) return s(days, "day");
  if (days > 364) return `${(days / 365.25).toFixed(1)} years`;
  return s(Math.floor(days / 7), "week") + (days % 7 ? ` ${s(days % 7, "day")}` : "");
}
// Per eye, newest first, as it stood at a visit: what that visit itself did, and anything later, is not history for it.
export function byEye(rows: Given[] | undefined, visit?: { encounter_id: string; date_of_service: string }) {   // on the chart itself there is no visit (null), and one typed in by hand belongs to none either
  const past = (rows ?? []).filter((t) => !t.removed_at && (!visit || ((!t.encounter_id || t.encounter_id !== visit.encounter_id) && t.done_on <= visit.date_of_service)));
  return ["OD", "OS", "NA"].map((eye) => ({ eye, rows: past.filter((t) => t.eye === eye) })).filter((g) => g.rows.length);
}
