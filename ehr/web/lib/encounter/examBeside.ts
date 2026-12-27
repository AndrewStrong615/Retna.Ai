// Today's exam beside the last signed one (components/encounter/ExamBeside.tsx; the earlier words come from backend/app/exam_beside.py or the visit's own last exam). Pure (e2e/exam_beside_unit.mjs).
// It lays words side by side and judges nothing: never better, worse or changed. "The same words" only when they are the same words: "PCIOL" and "pseudophakic" stand beside each other.
import { unsure } from "../assistant/answer.ts";
import { EXAM, GLASSES } from "./model.ts";

/** `since` = the day these words were really written, when that visit took them over ("exam unchanged"). */
export type Was = { text: string; on: string; since?: string | null };
/** mine: only visits of whoever asks. theirs: the day of a colleague's newer one. bare: a newer visit without an exam (some = pupils, movements or fields alone). on: the last signed visit with an exam. parts null = the whole exam, else only these structures, and then each box may come from an earlier visit of its own. */
export type Then = { on: string | null; parts: string[] | null; eyes: string[]; fields: Record<string, Was>; amended: { on: string; text: string }[]; mine?: boolean; theirs?: string; bare?: { on: string; some: boolean } };
type LastExam = { on: string; findings: Record<string, string>; since: Record<string, string>; amended: string[] };
type Words = Record<string, unknown> | null | undefined;
/** tech: the technician's words of today, when the note has other ones. alone: only the technician wrote it. since: today's words were taken over from that day. */
export type Now = { text: string; tech?: string; alone?: true; since?: string | null };
export type Pair = { key: string; label: string; eye: "OD" | "OS" | "OU"; was?: Was; now?: Now };
/** differ: both visits describe it, in other words. same: in the same words. before / today: only one of them does. */
export type Beside = { differ: Pair[]; same: Pair[]; before: Pair[]; today: Pair[] };

/** Every box of the exam in the order of the page, without the glasses numbers. */
export const BOXES: { key: string; part: string; label: string; eye: Pair["eye"] }[] = [
  ...EXAM.filter(([k]) => k !== GLASSES).flatMap(([k, label]) => (["OD", "OS"] as const).map((eye) => ({ key: `${k}_${eye.toLowerCase()}`, part: k, label, eye }))), { key: "eom", part: "eom", label: "Motility", eye: "OU" }];
/** Spelling only: capitals, spaces and a full stop at the end. Every other sign counts, "+" and "-" above all. */
export const plain = (s: string) => s.toLowerCase().replace(/\s+/g, " ").replace(/[\s.,;]+$/, "").trim();
const text = (x: Words, k: string) => String(x?.[k] ?? "").trim();

/** The last signed exam as the visit holds it (backend/app/unchanged.py last_exam). */
export const ofLastExam = (e: LastExam | null | undefined): Then | null => (e ? {
  on: e.on, parts: null, eyes: [], fields: Object.fromEntries(Object.entries(e.findings).map(([k, t]) => [k, { text: String(t).trim(), on: e.on, since: e.since[k] ?? null }])),
  amended: e.amended.map((a) => { const m = /^Visit of (\d{4}-\d\d-\d\d): /.exec(a); return m ? { on: m[1], text: a.slice(m[0].length) } : { on: e.on, text: a }; }) } : null);

/** note: today's note. tech: what the technician wrote. taken: box -> the day today's words were taken over from. */
export function compare(then: Then, note: Words, tech: Words, taken: Record<string, string> = {}): Beside {
  const out: Beside = { differ: [], same: [], before: [], today: [] };
  for (const b of BOXES) {
    if ((then.parts && !then.parts.includes(b.part)) || (then.eyes.length && b.eye !== "OU" && !then.eyes.includes(b.eye))) continue;
    const mine = text(note, b.key), theirs = text(tech, b.key), was = then.fields[b.key], two = !!mine && !!theirs && plain(mine) !== plain(theirs);
    const now: Now | undefined = mine || theirs ? { text: mine || theirs, ...(two && { tech: theirs }), ...(!mine && { alone: true as const }), ...(mine && taken[b.key] && { since: taken[b.key] }) } : undefined;
    if (!was && !now) continue;
    // two words of today that differ from each other cannot both be the old ones
    out[!was ? "today" : !now ? "before" : !two && plain(was.text) === plain(now.text) ? "same" : "differ"].push({ key: b.key, label: b.label, eye: b.eye, ...(was && { was }), ...(now && { now }) });
  }
  return out;
}

/** Both eyes in one entry where everything about them is equal: "Lids, both eyes: normal". */
export function joined(rows: Pair[]): Pair[] {
  const out: Pair[] = [], of = (p: Pair) => JSON.stringify([p.label, p.was, p.now]);
  for (const p of rows) { const l = out.at(-1); if (l && l.eye === "OD" && p.eye === "OS" && of(l) === of(p)) out[out.length - 1] = { ...l, eye: "OU" }; else out.push(p); }
  return out;
}

/** The closed line under today's exam, or null: only when words of both visits differ. */
export const differLine = (then: Then | null, b: Beside, day: (d: string) => string): string | null =>
  then?.on && b.differ.length ? `${b.differ.length} finding${b.differ.length === 1 ? " reads" : "s read"} differently than on ${day(then.on)}${then.amended.length ? ", in a note that was corrected later" : ""}` : null;

type Visit = { encounter_id?: string | null; findings?: Record<string, unknown> | null; context?: any };
/** Why today's exam is not laid beside the earlier one, or null. */
export const notCompared = (enc: Visit, note: Words): string | null =>
  !enc.encounter_id ? "No visit is open here, so nothing is compared." : unsure(enc as Parameters<typeof unsure>[0]) ? `${unsure(enc as Parameters<typeof unsure>[0])} So today’s exam is not laid beside it.` : !note ? "There is no note of today yet, so nothing is compared." : null;
/** The day of the earlier words when it is one and the same for all of them. */
export const oneDay = (then: Then): string | null => { const days = new Set(Object.values(then.fields).map((f) => f.on)); return days.size === 1 ? [...days][0] : days.size ? null : then.on; };
/** There are no earlier words. The whole exam is the one of the last signed visit: when that one left this eye out, an older one may still describe it. */
export const nothing = (then: Then, day: (d: string) => string): string => { const eye = then.eyes.length ? `, ${then.eyes[0] === "OD" ? "right" : "left"} eye` : "";
  return !then.parts && then.on ? `the exam of ${day(then.on)} describes nothing of the ${then.eyes[0] === "OD" ? "right" : "left"} eye.` : `no signed visit ${then.mine ? "of yours " : ""}here describes ${then.parts ? "that part of the exam" : "the exam"}${eye}.`; };
/** The answer in one line. It counts nothing: the note may still change while it stands there. */
export const besideLine = (then: Then, why: string | null, day: (d: string) => string): string => {
  const on = oneDay(then);
  if (!Object.keys(then.fields).length) return `On the screen: ${nothing(then, day)}`;
  return why ? `${why} On the screen: what was described ${on ? `on ${day(on)}` : "before"}.` : `On the screen: today’s ${then.parts ? "words" : "exam"} beside ${on ? `${then.parts ? "those" : "the one"} of ${day(on)}` : "the last time each part was described"}.`;
};
/** What "exam unchanged" brought into today's note and still stands there as it came: box -> the day it was really described. */
export const takenOver = (review: { unchanged?: Record<string, string> } | null | undefined, last: LastExam | null | undefined, note: Words): Record<string, string> =>
  Object.fromEntries(Object.entries(review?.unchanged ?? {}).filter(([k]) => text(note, k) && (!last || String(last.findings[k] ?? "").trim().startsWith(text(note, k)))));
