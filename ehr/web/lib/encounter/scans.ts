// What stands in the read box of a scan nobody has read. The words come from the server (GET /encounters/{id}/scan-words,
// backend/app/scan_reads.py); this file only follows what the physician changed on the open note since. Pure, tested in e2e/scans_unit.mjs.
export type ExamWords = { field: string; label: string; text: string | null; drafted: string | null; held: boolean };
export type ScanWords = { study_id: string; kind: string; eye: string; said: string[]; maybe: string[]; exam: ExamWords[]; pick: "said" | null; silent?: boolean };
export type Chip = { from: string; text: string };

const same = (a?: string | null, b?: string | null) => (a ?? "").trim().toLowerCase() === (b ?? "").trim().toLowerCase();

/** own = the visit is this physician's own (somebody covering for them reads THEIR words).
 *  text = what stands in the box before anyone types; from = where it came from; chips = other words, one press each; note = why nothing was filled in.
 *  live = the findings of the open note as they are on the screen now (undefined when the visit is not being edited: the server's are current then). */
export function offer(w: ScanWords, live?: Record<string, any>, own = true): { text: string; from: string; chips: Chip[]; note: string } {
  const SAID = own ? "You said about this scan" : "The visit's physician said about this scan", MAYBE = own ? "You said, eye or scan not sure" : "The visit's physician said, eye or scan not sure";
  const exam = w.exam.map((x) => (live ? { ...x, text: live[x.field] || null } : x));
  const changed = exam.filter((x, n) => !same(x.text, x.drafted) || !same(w.exam[n].text, x.drafted));      // changed here, or in another window
  const said = w.said.join(". ");
  // a finding the review still holds open for its eye is not offered until the physician has changed it
  const mine = exam.filter((x) => x.text && (!x.held || !same(x.text, x.drafted))).map((x) => ({ from: `From ${own ? "your" : "the"} ${x.label.toLowerCase()} exam`, text: `${x.label}: ${x.text}` }));
  const chips = [...(said ? [{ from: SAID, text: said }] : []), ...w.maybe.map((text) => ({ from: MAYBE, text })), ...mine];
  let pick: Chip | null = null, note = "";
  if (w.pick === "said" && said) {
    if (changed.length) note = `The ${changed[0].label.toLowerCase()} finding was changed after dictating. Choose the words that are right.`;
    else pick = chips[0];
  }
  const text = pick?.text ?? "";
  return { text, from: pick?.from ?? "", chips: chips.filter((c) => c.text !== text), note };
}

/** The words the signing window's one press "These are my reads" takes for a scan: those that stand in its box, or, when the dictation said nothing at all
 *  about this kind of scan (silent), its one exam finding. Several findings, or words the server could not place, need a press of their own. */
export const quick = (w: ScanWords, o: ReturnType<typeof offer>): Chip | null =>
  o.text ? { from: o.from, text: o.text } : w.silent && o.chips.length === 1 && w.exam.filter((x) => x.text || x.drafted).length === 1 ? o.chips[0] : null;

type Pic = { status: string; laterality: string }; type Study = { study_id: string; kind: string; encounter_id: string | null; study_at: string | null; study_local: string | null; created_at: string; instances: Pic[] };
const day = (s: Study) => String(s.study_at ?? s.study_local ?? s.created_at).slice(0, 10), dated = (s: Study) => !!(s.study_at ?? s.study_local);
/** The pictures of the last day before this visit with a scan of the same kind and eye: by the eye of each PICTURE, so an earlier study filed for
 *  both eyes counts too. A scan with a recorded date goes before one without. `visitDay` and not the camera's date of today's scan, which may be
 *  wrong. newer = a scan without a date was filed after it, so it may not be the last. null when the eye is not recorded: a picture of the other eye must never stand beside it. */
export function lastTime<S extends Study>(studies: S[], today: S, eye: string, visitDay: string): { s: S; all: S[]; imgs: S["instances"]; newer: boolean } | null {
  if (!EYES.includes(eye)) return null;
  const fits = (i: Pic) => i.status === "stored" && (i.laterality === eye || (eye === "OU" ? EYES.includes(i.laterality) : i.laterality === "OU"));
  const all = studies.filter((s) => s.kind === today.kind && s.study_id !== today.study_id && s.encounter_id !== (today.encounter_id ?? "") && day(s) < visitDay && s.instances.some(fits))
    .sort((a, b) => +dated(b) - +dated(a) || day(b).localeCompare(day(a)));
  const same = all.filter((s) => dated(s) === dated(all[0]) && day(s) === day(all[0]));      // right and left eye are often two studies of one day
  const exact = same.filter((s) => s.instances.some((i) => i.status === "stored" && i.laterality === eye)), use = exact.length ? exact : same;
  return use.length ? { s: use[0], all: use, newer: dated(use[0]) && all.some((s) => !dated(s) && day(s) > day(use[0])), imgs: use.flatMap((s) => s.instances.filter(fits)) } : null;
}

const KIND_ORDER = ["oct_macula", "oct_nerve", "visual_field", "fundus_photo"], EYES = ["OD", "OS", "OU"];
const at = (list: string[], x: string) => (list.indexOf(x) + 1 || 9);
/** Treated eye first, then right before left; the OCT of the macula first. */
export const inOrder = <T extends { kind: string; eye: string }>(rows: T[], treated: string[] = []): T[] =>
  [...rows].sort((a, b) => +!treated.includes(a.eye) - +!treated.includes(b.eye) || at(EYES, a.eye) - at(EYES, b.eye) || at(KIND_ORDER, a.kind) - at(KIND_ORDER, b.kind));
