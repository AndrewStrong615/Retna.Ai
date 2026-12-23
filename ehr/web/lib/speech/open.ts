// What the physician still has to say about dictated words before a note is made from them: passages that got no words, and words that sound like a drug name but are
// none. Read from the text itself, so correcting it by hand answers a question too, and nothing can be open that is no longer there.
import { eyeWords } from "./eyewords.ts";
import { findNames, type Place } from "./names.ts";

export const MISSING = /\[words missing (\d\d:\d\d:\d\d)\]/;
const OPEN = /\[words missing[^\]\n]{0,9}\]?|words missing \d\d:\d\d:\d\d\]?/g;   // also one with a bracket or a digit deleted by hand: only words, or "Nothing missing", answer it
const blank = (text: string) => text.replace(OPEN, (m) => ".".repeat(m.length));   // a mark is no word: names are looked for around it
let last = 0;
/** A mark for speech without words, named after the time it was said (each one only once). */
export function mark(when: number): string {
  last = Math.max(Math.floor(when / 1000), last + 1);
  return `[words missing ${new Date(last * 1000).toTimeString().slice(0, 8)}]`;
}
export type Question = { kind: "missing"; start: number; end: number; time: string } | ({ kind: "name" } & Place & { before: string; after: string });

/** "Leave as it is" is about one place, so it is remembered with the words beside it in its sentence: "with Elia" is a daughter, "injected Elia" is not. */
export const placeKey = (raw: string, start: number, end: number, text = blank(raw)) => [/([A-Za-z'’]*)[^A-Za-z.;]*$/.exec(text.slice(0, start))![1], text.slice(start, end), /^[^A-Za-z.;]*([A-Za-z'’]*)/.exec(text.slice(end))![1]].join("|").toLowerCase();
export function questions(text: string, chart: string[], kept: Set<string>): Question[] {
  const out: Question[] = [];
  for (const m of text.matchAll(OPEN)) out.push({ kind: "missing", start: m.index, end: m.index + m[0].length, time: MISSING.exec(m[0])?.[1] ?? "" });
  const words = blank(text);
  for (const p of findNames(words, chart)) if (!kept.has(placeKey(words, p.start, p.end)))
    out.push({ kind: "name", ...p, before: (/(?:\S+\s+){0,3}$/.exec(words.slice(0, p.start))?.[0] ?? "").replace(/^.*[.;]\s+/s, ""), after: (/^(?:[^\S.;]*[^\s.;]+){0,4}/.exec(words.slice(p.end))?.[0] ?? "") });
  return out.sort((a, b) => a.start - b.start);
}
/** `text` with one place replaced; a verb that was glued to a misheard name gets its space back ("Addorzol" -> "Add dorzolamide"). */
export const put = (text: string, q: { start: number; end: number }, by: string) => {
  const a = text.slice(0, q.start), b = text.slice(q.end);
  if (!by && /^\s*[.,;]/.test(b)) return (a.replace(/[\s,]+$/, "") + b.trimStart()).trim();
  return by ? a + (/[A-Za-z]$/.test(a) ? " " : "") + by + b : (a.trimEnd() + (a.trim() ? " " : "") + b.trimStart()).trim();
};
/** A name the page wrote by itself, what was heard, and the words around it: "Put back" must hit this place and not the same name dictated elsewhere. */
export type Wrote = { heard: string; name: string; before: string; after: string; eye?: boolean };   // eye = an eye word (eyewords.ts), not a drug
/** Writes the chart's names and misheard eye words into one new passage. What may be a drug stays a question about a drug. */
export function fill(text: string, chart: string[], kept: Set<string>): { text: string; wrote: Wrote[] } {
  const wrote: Wrote[] = [], words = blank(text), names = findNames(words, chart); let out = "", from = 0; const at: number[] = [];
  const all = [...names.filter((p) => p.known).map((p) => ({ start: p.start, end: p.end, heard: p.heard, name: p.options[0], eye: false })), ...eyeWords(words).filter((e) => !names.some((p) => p.start < e.end && e.start < p.end)).map((e) => ({ ...e, eye: true }))];
  for (const p of all.sort((a, b) => a.start - b.start)) if (!kept.has(placeKey(words, p.start, p.end))) {
    out += text.slice(from, p.start); if (!p.eye && /[A-Za-z]$/.test(out)) out += " ";
    at.push(out.length); wrote.push({ heard: p.heard, name: p.name, before: "", after: "", eye: p.eye }); out += p.name; from = p.end;
  }
  out += text.slice(from);
  return { text: out, wrote: wrote.map((w, i) => ({ ...w, before: out.slice(Math.max(0, at[i] - 25), at[i]), after: out.slice(at[i] + w.name.length).slice(0, 25) })) };
}
/** Where that name stands now: its place, -1 = nobody can say which one it was (the words around it were changed), null = no longer in the text. */
export function placeOf(text: string, w: Wrote): number | null {
  const all = (s: string) => { const r: number[] = []; for (let i = text.indexOf(s); i >= 0; i = text.indexOf(s, i + 1)) r.push(i); return r; };
  for (const [a, b] of all(w.name).length === 1 ? [[25, 25], [25, 6], [6, 25]] : [[25, 25]]) {   // fewer words on one side (a word close by was put back) only if the name stands there once: else "Put back" could hit the other eye
    const before = w.before.slice(-a), exact = all(before + w.name + w.after.slice(0, b)); if (exact.length === 1) return exact[0] + before.length;
  }
  return text.includes(w.name) ? -1 : null;
}
/** The names on a patient's chart, as the chart writes them. */
export const chartOf = (c: any): string[] => [...[...(c?.medications ?? []), ...(c?.stopped_medications ?? [])].map((m: any) => m.name), ...(c?.allergies ?? []).map((a: any) => a.substance), ...(c?.treatments ?? []).map((t: any) => t.drug)].filter(Boolean);
