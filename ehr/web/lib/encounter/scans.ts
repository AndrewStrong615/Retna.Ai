// What stands in the read box of a scan nobody has read. The words come from the server (GET /encounters/{id}/scan-words,
// backend/app/scan_reads.py); this file only follows what the physician changed on the open note since. Pure, tested in e2e/scans_unit.mjs.
export type ExamWords = { field: string; label: string; text: string | null; drafted: string | null; held: boolean };
export type ScanWords = { study_id: string; kind: string; eye: string; said: string[]; maybe: string[]; exam: ExamWords[]; pick: "said" | "exam" | null };
export type Chip = { from: string; text: string };

const same = (a?: string | null, b?: string | null) => (a ?? "").trim().toLowerCase() === (b ?? "").trim().toLowerCase();

/** own = the visit is this physician's own (somebody covering for them reads THEIR words).
 *  text = what stands in the box before anyone types; from = where it came from; chips = other words, one press each; note = why nothing was filled in.
 *  live = the findings of the open note as they are on the screen now (undefined when the visit is not being edited: the server's are current then). */
export function offer(w: ScanWords, live?: Record<string, any>, own = true): { text: string; from: string; chips: Chip[]; note: string } {
  const SAID = own ? "You said about this scan" : "The visit's physician said about this scan", MAYBE = own ? "You said, eye or scan not sure" : "The visit's physician said, eye or scan not sure";
  const exam = w.exam.map((x) => (live ? { ...x, text: live[x.field] || null } : x));
  const changed = exam.filter((x) => !same(x.text, x.drafted));
  const said = w.said.join(". ");
  // a finding the review still holds open for its eye is not offered until the physician has changed it
  const mine = exam.filter((x) => x.text && (!x.held || !same(x.text, x.drafted))).map((x) => ({ from: `From ${own ? "your" : "the"} ${x.label.toLowerCase()} exam`, text: `${x.label}: ${x.text}` }));
  const chips = [...(said ? [{ from: SAID, text: said }] : []), ...w.maybe.map((text) => ({ from: MAYBE, text })), ...mine];
  let pick: Chip | null = null, note = "";
  if (w.pick === "said" && said) {
    if (changed.length) note = `The ${changed[0].label.toLowerCase()} finding was changed after dictating. Choose the words that are right.`;
    else pick = chips[0];
  } else if (w.pick === "exam" && mine.length === exam.length && mine.length) pick = { from: mine.length > 1 ? own ? "From your exam" : "From the exam" : mine[0].from, text: mine.map((m) => m.text).join(". ") };
  const text = pick?.text ?? "";
  return { text, from: pick?.from ?? "", chips: chips.filter((c) => c.text !== text && !(pick && w.pick === "exam" && mine.includes(c))), note };
}

const KIND_ORDER = ["oct_macula", "oct_nerve", "visual_field", "fundus_photo"], EYES = ["OD", "OS", "OU"];
const at = (list: string[], x: string) => (list.indexOf(x) + 1 || 9);
/** Treated eye first, then right before left; the OCT of the macula first. */
export const inOrder = <T extends { kind: string; eye: string }>(rows: T[], treated: string[] = []): T[] =>
  [...rows].sort((a, b) => +!treated.includes(a.eye) - +!treated.includes(b.eye) || at(EYES, a.eye) - at(EYES, b.eye) || at(KIND_ORDER, a.kind) - at(KIND_ORDER, b.kind));
