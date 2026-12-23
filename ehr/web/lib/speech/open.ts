// What the physician still has to say about dictated words before a note is made from them: passages that got no words, and words that sound like a drug name but are
// none. Read from the text itself, so correcting it by hand answers a question too, and nothing can be open that is no longer there.
import { findNames, type Place } from "./names.ts";

export const MISSING = /\[words missing (\d\d:\d\d:\d\d)\]/;
let last = 0;
/** A mark for speech without words, named after the time it was said (each one only once). */
export function mark(when: number): string {
  last = Math.max(Math.floor(when / 1000), last + 1);
  return `[words missing ${new Date(last * 1000).toTimeString().slice(0, 8)}]`;
}
export type Question = { kind: "missing"; start: number; end: number; time: string } | ({ kind: "name" } & Place & { before: string; after: string });

export function questions(text: string, chart: string[], kept: Set<string>): Question[] {
  const out: Question[] = [];
  for (const m of text.matchAll(new RegExp(MISSING, "g"))) out.push({ kind: "missing", start: m.index, end: m.index + m[0].length, time: m[1] });
  const words = text.replace(new RegExp(MISSING, "g"), (m) => ".".repeat(m.length));
  for (const p of findNames(words, chart)) if (!kept.has(p.heard.toLowerCase()))
    out.push({ kind: "name", ...p, before: (/(?:\S+\s+){0,3}$/.exec(words.slice(0, p.start))?.[0] ?? "").replace(/^.*[.;]\s+/s, ""), after: (/^(?:[^\S.;]*[^\s.;]+){0,4}/.exec(words.slice(p.end))?.[0] ?? "") });
  return out.sort((a, b) => a.start - b.start);
}
/** `text` with one place replaced; a verb that was glued to a misheard name gets its space back ("Addorzol" -> "Add dorzolamide"). */
export const put = (text: string, q: { start: number; end: number }, by: string) => {
  const a = text.slice(0, q.start), b = text.slice(q.end);
  return by ? a + (/[A-Za-z]$/.test(a) ? " " : "") + by + b : (a.trimEnd() + (/^\s*[.,;]/.test(b) || !a.trim() ? "" : " ") + b.trimStart()).trim();
};
/** The names on a patient's chart, as the chart writes them. */
export const chartOf = (c: any): string[] => [...[...(c?.medications ?? []), ...(c?.stopped_medications ?? [])].map((m: any) => m.name), ...(c?.allergies ?? []).map((a: any) => a.substance), ...(c?.treatments ?? []).map((t: any) => t.drug)].filter(Boolean);
