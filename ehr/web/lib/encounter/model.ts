// Shapes and pure helpers for the physician workspace. Types mirror what the production API returns today
// (GET /encounters/{id}, POST /encounters/{id}/process); nothing here decides anything clinical: review items,
// alerts, laterality and coding are all the server's. The few helpers below only format or compare what the chart holds.
import type { Quote } from "./treatments";
export type Code = { code: string; description: string; modifiers: string[] };
/** What was dictated or typed after the note was made from `made` ("" = nothing): the added words when they follow it, else the whole changed text. */
export function saidSince(transcript: string, made: string): string {
  const flat = (s: string) => s.replace(/\s+/g, " ").trim(), now = flat(transcript), was = flat(made);
  return now === was ? "" : was && now.startsWith(was + " ") ? now.slice(was.length + 1) : now;
}
/** true: the dictation the note was made from was itself changed (not only added to). */
export const changedSince = (transcript: string, made: string) => !!made.trim() && !!transcript.trim() && saidSince(transcript, made) === transcript.replace(/\s+/g, " ").trim();
/** The words of the changed dictation from the first difference to the last: what the note does not hold ("" = words were only taken out). */
export function reworded(transcript: string, made: string): string {
  const now = transcript.trim().split(/\s+/), was = made.trim().split(/\s+/);
  let a = 0, z = 0;
  while (a < now.length && now[a] === was[a]) a++;
  while (z < Math.min(now.length, was.length) - a && now[now.length - 1 - z] === was[was.length - 1 - z]) z++;
  return now.slice(a, now.length - z).join(" ");
}
/** `whole` holds `part` as sentences of its own: it begins with it, or `part` stands between two sentence ends (`end`: only at its very end).
 *  "CME OD." does not stand in "No CME OD.". When unsure: no, and the words are asked about instead of dropped. */
export function stands(whole: string, part: string, end = false): boolean {
  const flat = (s: string) => s.replace(/\s+/g, " ").trim(), w = flat(whole), p = flat(part);
  if (!p || w === p || (!end && w.startsWith(p + " "))) return true;
  for (let i = w.indexOf(p, 1); i >= 0; i = w.indexOf(p, i + 1)) if (/[.!?] $/.test(w.slice(0, i)) && (i + p.length === w.length || (!end && /[.!?]$/.test(p) && w[i + p.length] === " "))) return true;
  return false;
}
/** The dictation box when the note on screen is replaced by one the server made from `now`: words that are in no note yet stay, after the server's.
 *  now = "" with a note before: that dictation was erased on the server (a recording discarded, consent withdrawn), so only words added to it stay. */
export function carry(transcript: string, made: string, now: string): string {
  const more = saidSince(transcript, made), flat = (s: string) => ` ${s.replace(/\s+/g, " ").trim()} `;
  if (!more || stands(now, transcript)) return now;
  if (flat(now) === flat(made)) return transcript;   // the same dictation: nothing to replace
  if (now.trim() && flat(transcript).startsWith(flat(now))) return transcript;   // the server's words and then more (added words whose answer got lost)
  if (!now.trim() && changedSince(transcript, made)) return "";
  return now.trim() ? now.trimEnd() + "\n" + more : more;
}
/** A line of the plan that nobody is told about (backend/app/plan_lines.py), and the order one press makes of it: the staff get it as a task at signing. */
export type PlanTask = { words: string; kind: string; who: string; eye: string };
export type Item = { kind: string; field: string | null; message: string; code?: string | null; lines?: ExamLine[]; rest?: string[]; own?: Own[]; rx?: Rx[]; write?: Write[]; test?: { code: string; description: string }; tasks?: PlanTask[]; again?: Again } & Unchanged;
/** Per quoted sentence of a "not in the draft" item (backend/app/own_words.py): its own part of the sentence, the eye that stands in that part, and advice of the
 *  same sentence nobody else asks about ("warm compresses twice a day"), which goes into the plan with it. */
export type Own = { words: string; eye: string; also?: string };
/** The dictated drug as the medication list would hold it. oral: a tablet has no eye. */
export type Rx = Own & { name: string; sig: string; oral?: boolean };
/** The words about a drug nobody could make a sure line of, laid out for the physician to correct. said: the sentences around them, which may speak against it. */
export type Write = Rx & { said: string };
/** "Write the prescription" while it is open: for which review item (none: from the signing window). pick: the eye still has to be chosen. */
export type Writing = { item?: string; rows: (Write & { pick?: boolean })[] };
/** Is this a whole visit, not a pause in the middle of one? Its assessment was said, as a heading, and behind it what happens next. "My impression of the cup"
 *  is talk, and the assessment of another visit, another person or a clinic ("last visit, assessment ...") does not count. */
export const saidAll = (t: string): boolean => [...t.matchAll(/(?:^|[.;,:\n]|\beyes?|\bo[dsu])\s*(?:assessment|impression|diagnosis)\b[\s:.,;]+(?!(?:of|for|from|was|made)\b)[a-z0-9]/gi)].some((m) =>
  !/\b(last|previous|prior|earlier|old|per|yesterday|ago|er|emergency|urgent|hospital|outside|mother|father|brother|sister|notes?|visit)\b/i.test(t.slice(0, m.index + 1).split(/[.;\n](?=\s|$)/).pop()!)
  && /\b(plan|return|follow[- ]?up|come back|back in|recheck|see (?:her|him|them|you)|start|stop|continue)\b/i.test(t.slice(m.index + m[0].length)));
/** One finding the server understood in dictated words (backend/app/said_findings.lines), word for word as it would be filed. eye null: the physician picks one of `eyes` (said: its sentence, when that names an eye). */
export type ExamLine = { structure: string; eye: "OD" | "OS" | "OU" | null; eyes?: ("OD" | "OS")[]; words: string; said?: string; instead?: string | null; since?: string };
/** "Exam unchanged" was said: the exam the lines come from, and what of it is not offered, with the reason (backend/app/unchanged.py). A line with `since` is that exam's, described on that day. */
export type Unchanged = { also?: string[]; last?: { on: string; provider: string } | null; out?: { structure: string; eye: "OD" | "OS" | "OU"; why: string; was: string | null }[] };
/** "Refill all drops" or "same plan" was said (backend/app/same_again.py): the rows one press files, what is not offered, and the last plan in full. */
export type AgainRow = { kind: "refill" | "test" | "return"; label: string; on: boolean; why: string | null; med?: Note["medications"][number]; order?: Note["orders"][number]; follow_up?: string };
export type Again = { rows: AgainRow[]; out: { label: string; why: string }[]; also: string[]; doubt: boolean; none: string | null;
  last: { on: string; provider: string; plan: string; follow_up: string; amended: string[] } | null };
/** The note with these rows. A refill is a line of the medication list word for word: the staff call it in, and the list stays as it is. */
export function fileAgain(n: Note, rows: AgainRow[]): Note {
  const alike = (a: { name: string; eye: string; sig: string }, b: typeof a) => a.name === b.name && a.eye === b.eye && a.sig === b.sig;
  return rows.reduce((x, r) => r.med ? { ...x, medications: [...x.medications.filter((m) => !alike(m, r.med!)), r.med] }
    : r.order ? { ...x, orders: x.orders.some((o) => o.title === r.order!.title && o.eye === r.order!.eye) ? x.orders : [...x.orders, r.order] }
    : { ...x, follow_up: r.follow_up ?? x.follow_up }, n);
}
/** "Put 2 refills, 1 test and the return visit in the note": exactly what the press files. */
export function sayAgain(rows: AgainRow[]): string {
  const n = (k: AgainRow["kind"]) => rows.filter((r) => r.kind === k).length, some = (k: number, one: string) => (k ? [`${k} ${one}${k > 1 ? "s" : ""}`] : []);
  const all = [...some(n("refill"), "refill"), ...some(n("test"), "test"), ...(n("return") ? ["the return visit"] : [])];
  return all.length ? `Put ${all.length > 1 ? `${all.slice(0, -1).join(", ")} and ${all.at(-1)}` : all[0]} in the note` : "Nothing is ticked";
}
export type Alert = { id: string; severity: string; message: string; source: string };
export type Findings = Record<string, string | null>;
export type Note = {
  sent_to_llm: string; model: string; draft_version: number | null; simulated: boolean; provisional?: boolean;
  findings: Findings; problems: string[]; total_charges: number; review: Item[]; alerts: Alert[];
  evidence: { field: string; quote: string }[]; orders: { kind: string; title: string; eye: string }[];
  medications: { name: string; eye: string; sig: string; refill?: boolean }[]; follow_up: string | null;      // refill: a line of the list, once more from the pharmacy
  billing: { visit_code: Code; procedures: Code[]; diagnostics: Code[]; icd10_codes: { code: string; description: string; eye: string }[]; ncci_flags: string[] };
  ambient?: { session_id: string };   // made from this recorded conversation
  told?: string[];                    // sentences pressed at the visit assistant, whose rows stand in this note (backend/app/told.py)
  added?: Added | null;               // what the words added last brought into the note (backend/app/additions.py)
  treatments?: { code: string; eye: string; drug: string | null; lot?: string | null }[] | null; drugs_heard?: string[]; drug_quotes?: Quote[];   // which drug each procedure used (treatments.ts)
};
/** A row of a pressed instruction or of the doctor's own plan (adapter.ts FiledRow), put into the note as if the physician had typed it. */
export const withRow = (n: Note, r: { list: "orders"; kind: string; title: string; eye: string } | { list: "medications"; name: string; eye: string; sig: string } | { list: "follow_up" | "plan"; text: string }): Note =>
  r.list === "orders" ? { ...n, orders: [...n.orders, { kind: r.kind, title: r.title, eye: r.eye }] }
  : r.list === "medications" ? { ...n, medications: [...n.medications, { name: r.name, eye: r.eye, sig: r.sig }] }
  : r.list === "follow_up" ? { ...n, follow_up: r.text }
  : { ...n, findings: { ...n.findings, plan_text: `${String(n.findings.plan_text ?? "").trim().replace(/([^.!?])$/, "$1.")} ${r.text}`.trim() } };
const ofPlan = (s: string) => { if (!s.startsWith('{"own_plan":')) return null; try { const { own_plan, ...row } = JSON.parse(s); void own_plan; return row; } catch { return null; } };
const COMMA_EYE: Record<string, string> = { OD: ", right eye", OS: ", left eye", OU: ", both eyes" };
const rowSays = (r: any) => r.text ? String(r.text).replace(/[.\s]+$/, "") : `${r.title ?? r.name}${COMMA_EYE[r.eye] ?? ""}${r.sig ? `: ${r.sig}` : ""}`;
export const inNote = (n: Note, r: any): boolean => (r.list === "orders" ? n.orders.some((o) => o.title === r.title && o.eye === r.eye) : r.list === "medications" ? n.medications.some((m) => m.name === r.name && m.eye === r.eye && m.sig === r.sig)
  : r.list === "follow_up" ? n.follow_up === r.text : !!n.findings.plan_text?.includes(r.text));
/** The entries of `told` in words: pressed sentences as they were said, and those rows of an own plan that still stand in the note. */
export function toldSays(told: string[], note: Pick<Note, "orders" | "medications" | "follow_up" | "findings">): string {
  const own = told.flatMap((s) => { const r = ofPlan(s); return r && inNote(note as Note, r) ? [rowSays(r)] : []; }), said = told.filter((s) => !ofPlan(s));
  return [...(said.length ? [`Told to the assistant and added with a press: ${said.join(" ")}`] : []), ...(own.length ? [`Added from the physician\u2019s own saved plan: ${own.join("; ")}.`] : [])].join(" ");
}
/** Rows of an own plan that stood in the note `was`, also with another eye or other directions, and that the note made anew does not hold. */
export const notPutBack = (was: Note | null, now: Note): string[] => (was?.told ?? []).flatMap((s) => {
  const r = ofPlan(s); if (!r || inNote(now, r)) return [];
  if (inNote(was!, r)) return [rowSays(r)];
  const hand = r.list === "orders" ? was!.orders.find((o) => o.title === r.title) : r.list === "medications" ? was!.medications.find((m) => m.name === r.name) : null;
  return hand && !inNote(now, { ...hand, list: r.list }) ? [rowSays(hand)] : [];
});
/** The recording a draft was made from ("" = dictated or typed). Its words may only come back through that recording, never through a new note made
 *  from the dictation box: the server could not erase that one when the recording is discarded or consent is withdrawn. */
export const recordingOf = (n?: { ambient?: { session_id?: string } } | null) => n?.ambient?.session_id ?? "";
/** `made` for carry() when the note `was` is replaced by `next`: a conversation that replaces a dictated note holds none of that note's words, so all of
 *  them stay in the box and are asked about. Words of another recording never do: only what was added to them is the physician's own. */
export const madeUnder = (made: string, was: Parameters<typeof recordingOf>[0], next: Parameters<typeof recordingOf>[0]) =>
  recordingOf(next) && !recordingOf(was) ? "" : made;

// ---- Words added after the note was made ------------------------------------------------------------------------------
// The server puts them into free places only. Where something else stands already it asks, and `choices` holds both values of that question.
type ListName = "medications" | "orders" | "procedures" | "diagnostics" | "icd10_codes";
export type Choice = { item: [string, string]; field?: string; list?: ListName; old: any; new: any; message: string; was: string; say: string; plan?: string; plan_new?: string | null;
  /** a correction that the note made anew does not hold (backend/app/kept.py): new = the physician's, null = it was taken out; gone = the sentence that was changed */ kept?: boolean; gone?: string };
export type Added = { words: string; nothing: boolean; fields: string[]; lines: { list: ListName; say: string }[]; choices: Choice[] };
export const ADDED_WORDS = "added_words";
export const choiceOf = (n: Note, i: { kind: string; field: string | null; message: string }) =>
  n.added?.choices.find((c) => c.item[0] === i.kind && c.item[1] === i.field && i.message.split(" | ").includes(c.message)) ?? null;   // message: another question about that line later on is not this one
// the same line, in whatever order its fields come: the database gives them back in an order of its own
const inOrder = (_: string, v: unknown) => v && typeof v === "object" && !Array.isArray(v) ? Object.fromEntries(Object.entries(v).sort(([a], [b]) => (a < b ? -1 : 1))) : v;
const same = (a: unknown, b: unknown) => JSON.stringify(a, inOrder) === JSON.stringify(b, inOrder);
const linesOf = (n: Note, l: ListName): any[] => (l === "medications" || l === "orders" ? n[l] : n.billing[l]);
const withLines = (n: Note, l: ListName, v: any[]): Note => (l === "medications" || l === "orders" ? { ...n, [l]: v } : { ...n, billing: { ...n.billing, [l]: v } });
/** The sentence of the plan that still says the old value, while it stands there ("" = none). */
export const planSays = (n: Note, c: Choice) => (c.plan && n.findings.plan_text?.includes(c.plan) ? c.plan : "");
/** The note with the new value in the place of the old one, also in the plan where a sentence says just that; null when there is nothing to replace (any more). */
export function useNew(note: Note, c: Choice): Note | null {
  const n = c.plan_new && planSays(note, c) ? { ...note, findings: { ...note.findings, plan_text: note.findings.plan_text!.replace(c.plan!, () => c.plan_new!) } } : note;
  if (c.gone !== undefined && c.field) { const have = n.findings[c.field]?.trim() ?? "";      // a changed sentence of the assessment or plan: behind what stands there now
    return !c.say || have.includes(c.say) ? null : { ...n, findings: { ...n.findings, [c.field]: [have && !/[.;!?]$/.test(have) ? have + "." : have, c.say].filter(Boolean).join(" ") } }; }
  if (c.field === "follow_up") return n.follow_up === c.new ? null : { ...n, follow_up: c.new };
  if (c.field) return (n.findings[c.field] ?? null) === c.new ? null : { ...n, findings: { ...n.findings, [c.field]: c.new } };
  const at = c.list && c.old ? linesOf(n, c.list).findIndex((x) => same(x, c.old)) : -1;
  return at < 0 ? null : withLines(n, c.list!, c.new === null ? linesOf(n, c.list!).filter((x) => !same(x, c.old)) : linesOf(n, c.list!).map((x, j) => (j === at ? c.new : x)));
}
/** What the note holds now where the question is about; "" = nothing there, null = the line it was about is gone or was changed. */
export const nowSays = (n: Note, c: Choice): string | null => (c.field === "follow_up" ? n.follow_up ?? "" : c.field ? n.findings[c.field] ?? "" : c.old && !linesOf(n, c.list!).some((x) => same(x, c.old)) ? null : c.was);
/** What the physician changed in the draft, one short line each: "timolol, left eye", "no Visual field". */
export function yourChanges(n: Note, base: Note): string[] {
  const eyes = COMMA_EYE, out: string[] = [];
  const word = (l: ListName, x: any): string => l === "medications" ? `${x.name}${eyes[x.eye] ?? ""}` : l === "orders" ? x.title.replace(/^Order /, "") + (/\b(?:O[DSU]|eyes?)\b/.test(x.title) ? "" : eyes[x.eye] ?? "") : [x.code, ...(l === "procedures" ? x.modifiers ?? [] : [])].join("-");
  const about = (l: ListName, x: any): string => l === "medications" ? x.name.toLowerCase().split(/[\s,]/)[0] : l === "orders" ? x.title.toLowerCase().replace(/^order |\b(?:o[dsu]|both|right|left|eyes?)\b|[^a-z0-9 ]/g, "").trim() : x.code;
  for (const l of ["medications", "orders", "procedures", "diagnostics", "icd10_codes"] as const) {
    const mine = linesOf(n, l), was = linesOf(base, l);
    out.push(...mine.filter((x) => !was.some((y) => same(x, y))).map((x) => word(l, x) + (l === "medications" && was.some((y) => word(l, x) === word(l, y)) ? `: ${x.sig}` : "")), ...was.filter((y) => !mine.some((x) => same(x, y) || about(l, x) === about(l, y))).map((y) => `no ${word(l, y)}`));
  }
  if (n.billing.visit_code.code !== base.billing.visit_code.code) out.push(n.billing.visit_code.code ? `visit code ${n.billing.visit_code.code}` : "no visit code");
  if ((n.follow_up ?? "") !== (base.follow_up ?? "")) out.push(n.follow_up || "no return visit");
  for (const k of new Set([...Object.keys(n.findings), ...Object.keys(base.findings)])) if ((n.findings[k] ?? "") !== (base.findings[k] ?? "")) {
    const [, what, side] = k.match(/^(.*?)(?:_(od|os))?$/)!;
    out.push(k === "assessment_text" ? "the assessment" : k === "plan_text" ? "the plan" : `${what.replace(/_/g, " ")}${side ? (side === "od" ? " right eye" : " left eye") : ""}`);
  }
  return [...new Set(out)];
}
/** The words added last, as far as they still stand in the note as they came. */
export const stillAdded = (n: Note, base: Findings): { fields: string[]; lines: string[] } => ({
  fields: (n.added?.fields ?? []).filter((k) => (k === "follow_up" ? n.follow_up : n.findings[k]) && (k === "follow_up" || (k.endsWith("_text") ? n.findings[k]!.includes(base[k]?.split(/(?<=[.;])\s+/).at(-1) ?? "") : n.findings[k] === base[k]))),
  lines: (n.added?.lines ?? []).filter((x) => linesOf(n, x.list).some((l) => sayLine(x.list, l) === x.say)).map((x) => x.say) });
/** A line in the words of additions.LISTS (server): how an added line is found again. */
export const sayLine = (l: ListName, x: any): string => { const eye = x.eye && x.eye !== "NA" ? ` (${x.eye})` : "";
  return l === "medications" ? `${x.refill ? "refill " : ""}${x.name} ${x.eye} ${x.sig}` : l === "orders" ? x.title + eye : l === "icd10_codes" ? `${x.code} ${x.description}${eye}` : `${x.description || x.code} ${[x.code, ...(l === "procedures" ? x.modifiers ?? [] : [])].join("-")}`; };
/** The note with the new line beside the old one (lists only). */
export const keepBoth = (n: Note, c: Choice): Note | null => (!c.list || !c.new || linesOf(n, c.list).some((x) => same(x, c.new)) ? null : withLines(n, c.list, [...linesOf(n, c.list), c.new]));
/** "Check the note: “…” has no place": those words at the end of the plan, as the physician said them. Words that may change something (stop the drops)
 *  are not offered for it: in the plan they would change nothing. */
export function intoPlan(n: Note, i: Item): Note | null {
  const said = i.message.match(/^Check the note: “(.*)” has no place/)?.[1], plan = n.findings.plan_text?.trim() ?? "";
  return !said || plan.includes(said) ? null : { ...n, findings: { ...n.findings, plan_text: plan ? plan.replace(/[.;]$/, "") + ". " + said : said } };
}

/** The note with these dictated words at the end of the plan, or null when there is nothing to add. */
export function planAdds(n: Note, said: string[]): Note | null {
  const plan = n.findings.plan_text?.trim() ?? "", more = said.filter((x) => !plan.includes(x));
  return more.length ? { ...n, findings: { ...n.findings, plan_text: [plan && !/[.;!?]$/.test(plan) ? plan + "." : plan, ...more].filter(Boolean).join(" ") } } : null;
}

export const GLASSES = "refraction";      // glasses measurements, one written line per eye (backend/app/refraction.py)
export const EXAM: [string, string, string][] = [
  [GLASSES, "Glasses", "Refraction"],
  ["lids", "Lids", "Anterior"], ["conjunctiva", "Conjunctiva", "Anterior"], ["cornea", "Cornea", "Anterior"],
  ["anterior_chamber", "Anterior chamber", "Anterior"], ["iris", "Iris", "Anterior"], ["lens", "Lens", "Anterior"],
  ["vitreous", "Vitreous", "Posterior"], ["macula", "Macula", "Posterior"], ["optic_nerve", "Optic nerve", "Posterior"],
  ["vessels", "Vessels", "Posterior"], ["periphery", "Periphery", "Posterior"],
  ["pupils", "Pupils", "Other"], ["visual_fields", "Visual fields", "Other"],
];
// The technician's numbers, shown above the exam while the note is open and in the signed note.
export const MEASURED: [string, string][] = [["va_sc", "Vision without correction"], ["va_cc", "Vision with correction"], ["iop", "Eye pressure"]];
// The review kinds that block signing (the server re-derives and enforces them; this only mirrors them for the screen).
export const BLOCKING = ["uncertain", "contradiction", "unsupported", "laterality"];
// "Dictated but not in the draft" (code not_in_draft): the physician's one-click answer. The dictated words go where the item
// says they belong, unchanged and visible for editing; the server then reviews the result like any other edit. A lost finding is
// not copied (the words may hold a spoken correction): the physician writes it.
export const NOT_IN_DRAFT = "not_in_draft";
export const TAKEN_OVER = "findings[taken over]";      // words of the last exam in this note, and something speaks against them by now
export const UNCHANGED = "findings[unchanged]";      // "exam same as last visit" was said
export const TESTS = "test_results";      // what tests measured, in the physician's own words, one text for both eyes (backend/app/test_results.py)
export const TEST_DONE = "test_done";     // a test done today that is not on the claim
/** One press puts that test on the claim. */
export const PLAN_LINE = "plan_line";
/** The lines that are not on the list of orders yet, and the note with some of them added. */
export const planTasks = (n: Note, i: Item): PlanTask[] => (i.code === PLAN_LINE ? i.tasks ?? [] : []).filter((t) => !n.orders.some((o) => o.title === t.words));
export const giveTasks = (n: Note, ts: PlanTask[]): Note => ({ ...n, orders: [...n.orders, ...ts.filter((t) => !n.orders.some((o) => o.title === t.words)).map((t) => ({ kind: t.kind, title: t.words, eye: t.eye }))] });
export const billTest = (n: Note, t: { code: string; description: string }): Note => n.billing.diagnostics.some((d) => d.code === t.code) ? n
  : { ...n, billing: { ...n.billing, diagnostics: [...n.billing.diagnostics, { ...t, modifiers: [] }] } };
const EYE_WORDS: Record<string, string> = { OD: "right eye", OS: "left eye", OU: "both eyes" };
/** The eyes that can be picked for a line now. */
export const canPick = (l: ExamLine) => l.structure === "eom" ? [] : l.eyes?.length === 2 ? ["OD", "OS", "OU"] : l.eyes ?? [];
/** One press on that question files the lines it shows, each into its own EMPTY field (glasses numbers also in the place of what the line names). eyes[i] = the eye picked for a line that came without one; no eye, not filed. */
export function fileLines(n: Note, lines: ExamLine[], eyes: (string | undefined)[]): Note {
  const put: Findings = {};
  lines.forEach((l, i) => {
    const eye = l.eye ?? eyes[i];
    if (l.structure === TESTS) {                          // one sentence behind the other; an eye that was picked is written behind the words
      const was = (put[TESTS] ?? n.findings[TESTS] ?? "").trim(), words = l.words.charAt(0).toUpperCase() + l.words.slice(1).replace(/[\s.,;]+$/, "");
      if (eye) put[TESTS] = `${was}${!was ? "" : /[.;!?]$/.test(was) ? " " : ". "}${words}${l.eye ? "" : `, ${EYE_WORDS[eye]}`}.`;
      return;
    }
    for (const e of eye === "OU" ? ["od", "os"] : eye ? [eye.toLowerCase()] : []) {
      const k = l.structure === "eom" ? "eom" : `${l.structure}_${e}`;
      if (l.structure === GLASSES) put[k] = l.words;      // the line shows what it stands instead of
      else if (isEmpty(n.findings[k]) && !put[k]?.split("; ").includes(l.words)) put[k] = put[k] ? `${put[k]}; ${l.words}` : l.words;
    }
  });
  return { ...n, findings: { ...n.findings, ...put } };
}
// "a prescription": the server found one plain instruction for one known drug (coverage._plain_rx). Every other wording (stopped,
// switched, avoided, conditional, two drugs in one sentence) goes to the plan as words.
// Only for a server that does not read the lines itself: one that does (`own`) and sent none was not sure ("Oh, she is asthmatic."), so nothing is offered.
const isRx = (i: Item) => !i.own && /^medications/.test(i.field ?? "") && / a prescription was dictated \("/.test(i.message) && !i.message.includes('" and "');
/** The lines one press may put on the medication list: as the server read them, or (a server that does not) the whole sentence of a plain instruction. */
const rxLines = (i: Item, transcript: string, eye?: string): (Omit<Rx, "words"> & { words: string })[] =>
  i.rx ? i.rx.map((x) => ({ ...x, eye: x.eye === "NA" && !x.oral ? eye ?? "NA" : x.eye }))
    : isRx(i) ? quoted(i).map((sig) => { const e = eyeSaid(sig, behind(transcript, sig)); return { name: i.field?.match(/\[(.*)\]$/)?.[1] ?? "", eye: e === "NA" ? eye ?? e : e, sig, words: sig }; }) : [];
/** A line of eye drops waits for its eye: without one nobody could use it. A tablet has none. */
const needsEye = (i: Item, transcript: string, eye?: string) => !!i.rx && rxLines(i, transcript, eye).some((x) => x.eye === "NA" && !x.oral);
/** What the open form files and what its button says; no note while a name, an eye or the directions are missing. */
export function writeRx(n: Note, rows: Writing["rows"], i?: Item): { label: string; note: Note | null } {
  const lines = rows.map((x) => ({ name: x.name.trim(), eye: x.eye, sig: x.sig.trim().replace(/\s+/g, " ") })), lacks = rows.some((x) => x.pick) ? "choose the eye" : lines.some((x) => !x.name) ? "write the name" : lines.some((x) => !x.sig) ? "write the directions" : "";
  if (lacks) return { label: `Prescribe: ${lacks} first`, note: null };
  const note = { ...n, medications: [...n.medications, ...lines] };
  return { label: "Prescribe " + lines.map((x) => `${x.name}${x.eye === "NA" ? "" : ", " + IN_EYE[x.eye]}: ${x.sig}`).join(" · ") + (i ? alsoSays(n, i, i.write) : ""), note: i ? withAlso(note, i, n, i.write) : note };
}
/** May a press on this item prescribe? */
export const canPrescribe = (i: Item) => !!i.rx || isRx(i);
// The button says exactly what the click files, so the decision to prescribe is the physician's, not the text matching's.
export function addLabel(n: Note, i: Item, transcript = "", eye?: string): string {
  const lines = /^medications/.test(i.field ?? "") ? rxLines(i, transcript, eye) : [];
  if (!lines.length) return (/^medications/.test(i.field ?? "") ? "Add to plan text only" : "Add to note") + alsoSays(n, i);
  if (needsEye(i, transcript, eye)) return `Prescribe ${lines.map((m) => m.name).join(", ")}: choose the eye first`;
  return "Prescribe " + lines.map((m) => `${m.name}${m.oral && m.eye === "NA" ? "" : ", " + (IN_EYE[m.eye] ?? "no eye given")}: ${i.rx ? m.sig : `“${m.sig}”`}`).join(" · ") + alsoSays(n, i, i.rx);
}
// An eye is filled in only when the words name exactly one ("right away" is not an eye). Two eyes in one sentence can be a spoken
// correction or two different things: the eye stays open and the physician picks it.
// "The patient left with her daughter" names no eye. after: the dictated words behind the sentence, which may correct it ("Correction, left eye.").
const WENT = /\b(patient|pt|she|he|they|who|refills?|doses?|drops?|none|nothing|samples?|had|has|have) left\b(?! (eye|upper|lower|lid|macula|cornea|lens|side|and right))|\bleft (the (clinic|office|room|building)|with (her|his|their|a|an|the)|in (good|stable)|home|before|early|after|on time)\b/gi;
const AGAIN = /\b(correction|correct that|sorry|oops|pardon|excuse me|mistake|my bad|hold on|wait|actually|i mean|meant|i said|misspoke|other eye|should (be|say|have been)|fix that|change (that|it)|make (that|it)|scratch|strike|wrong eye|rather|(it|that) was (the |left|right|o[ds]\b)|(it|that)'?s (the )?(left|right|o[ds]))\b/i;
const ONLY_EYE = /^(?=.*\b(left|right|od|os|ou|both)\b)(\W*\b(left|right|od|os|ou|both|eyes?|the|no|not|and|um|uh|oh|well|one|it|its|that|that's|was|is|side|only|just|today|now|we|i|did|done|injected|treated|in)\b)+\W*$/i;      // "Left.", "No, left eye.", "The left, not the right."
const eyeSaid = (said: string, after = "") => {
  const next = after.match(/[^.;\n]*\w[^.;\n]*/g)?.slice(0, 2) ?? [];
  const w = [said, ...next.filter((x) => AGAIN.test(x) || ONLY_EYE.test(x) || /,\s*(the )?(left|right|o[ds])( eye)?\W*$/i.test(x))].join(" ").replace(WENT, " ");
  const r = /\b((?<=\b(the|on|in|of) )right|right(?! (away|now|after|before)\b)|od)\b/i.test(w), l = /\b(left|os)\b/i.test(w), both = /\b(both|ou|bilateral|each eye)\b/i.test(w);
  return (r && l) || (both && (r || l)) ? "NA" : both ? "OU" : r ? "OD" : l ? "OS" : "NA";
};
// Whole sentences only ("|" = where one ends): "Do not stop timolol." does not hold "Stop timolol.", nor does "Stop timolol 0.25%."
const flat = (s: string | null | undefined) => (s ?? "").toLowerCase().replace(/[^a-z0-9%.]+/g, " ").trim();
const plain = (s: string | null | undefined) => `| ${(s ?? "").replace(/\?/g, " asked ").replace(/[.;]+(?=\s|$)/g, "|").toLowerCase().replace(/[^a-z0-9%.|]+/g, " ").replace(/[\s|]*\|[\s|]*/g, " | ").replace(/^[\s|]+|[\s|]+$/g, "")} |`;
// Or what follows a spoken ", plan,", when the item's drug or treatment is named there and only an assessment stands in front ("Stop timolol, plan, recheck" is not in the plan).
const inPlan = (n: Note, words: string, i: Item) => {
  const item = i.field?.match(/\[(.*)\]$/)?.[1];
  const [, head, tail] = words.match(/^(.*?)\bplan\s*[,:](.*)$/i) ?? [];
  const only = !!item && !!tail && tail.toLowerCase().includes(item) && /^\W*(assessment|impression)\b/i.test(head) && !head.toLowerCase().includes(item) && !/\b(stop\w*|start\w*|begin|off|quit|hold|held|increas\w*|decreas\w*|add|give\w*|gave|switch\w*|chang\w*|replac\w*|continue|use|refer|order|schedule|done|did|placed|performed|injected|removed|treated|today|times|daily)\b/i.test(head);
  const held = plain(n.findings.plan_text);      // an eye that was picked stands behind the words
  return [words, only ? tail : ""].some((w) => /\w/.test(w) && ["", ...Object.values(IN_EYE)].some((e) => held.includes(plain(e ? w.replace(/[.;\s]+$/, "") + ", " + e : w))));
};
/** The dictated sentences a not_in_draft item quotes (two when it is about both eyes), without the heading "Plan:"; [] for any other item. */
const quoted = (i: Item): string[] => i.code !== NOT_IN_DRAFT ? [] : (i.message.match(/ was dictated \("(.*)"\) but is not in the draft/)?.[1] ?? "").split('" and "').map((w) => w.replace(/^\W*(?:the )?plan\s*(?:[:,]|is\b)\s*/i, "")).filter(Boolean);
/** What a press files of each sentence: the item's own words when the server cut them out of a longer one. */
const ownWords = (i: Item): string[] => quoted(i).map((w, k) => i.own?.[k]?.words.replace(/^\W*(?:the )?plan\s*(?:[:,]|is\b)\s*/i, "") || w);
/** Advice from the same sentence that no other question brings up and the plan does not hold yet. */
const WHY_HERE = /^\s*(she is |he is |they are )?here (today )?for (a |an |the |her |his |their )?(\w+ )?(laser|injections?|slt|yag|lpi|prp|treatment|procedure|surgery)\b(?=,|\W*$)/i;   // the reason for the visit, no advice
const alsoOf = (n: Note, i: Item, from = i.own): string[] => quoted(i).flatMap((w, k) => {
  const a = from?.[k]?.also?.replace(WHY_HERE, "").replace(/^,\s*/, "");
  if (!a || inPlan(n, w, i)) return [];
  const words = (x: string) => ` ${(x.toLowerCase().match(/[a-z0-9%]+(\.\d+)?/g) ?? []).join(" ")} `, plan = n.findings.plan_text ?? "", has = words(plan), held = plan.split(/[,;]|[.!?](?!\d)/).map(words);
  const left = a.split(/,\s+/).filter((p) => !held.includes(words(p)));      // two drugs of one sentence bring the same advice: a whole clause the plan holds is not repeated
  return has.includes(words(a)) || !left.length ? [] : [left.join(", ")];
});
const alsoSays = (n: Note, i: Item, from = i.own) => alsoOf(n, i, from).map((a) => ` · in the plan: “${a}”`).join("");
const withAlso = (n: Note, i: Item, was: Note, from = i.own): Note => { const a = alsoOf(was, i, from); return a.length ? planWith(n, i, a.map((x) => x.replace(/[.;\s]+$/, "") + ".")) ?? n : n; };
/** These words at the end of the plan; a sentence the plan holds already is not written a second time (null = it holds them all). */
function planWith(n: Note, i: Item, each: string[]): Note | null {
  const more = each.filter((w) => !inPlan(n, w, i)).map((w, k, all) => k < all.length - 1 && !/[.;!?]$/.test(w) ? w + "." : w).join(" "), plan = n.findings.plan_text?.trim();
  return more ? { ...n, findings: { ...n.findings, plan_text: plan ? plan.replace(/[.;]$/, "") + "; " + more : more } } : null;
}
/** What was dictated right behind these words ("" when they are not found). */
const behind = (transcript: string, w: string) => { const flat = (x: string) => x.replace(/\s+/g, " ").trim(), t = flat(transcript), k = t.indexOf(flat(w)); return k < 0 ? "" : t.slice(k + flat(w).length); };
/** The eye of sentence k: the one the whole sentence names, else the one in the item's own words ("..., and Avastin injected in the right eye, both tolerated well"), unless anything in or behind the sentence may correct it. */
const eyeIn = (i: Item, k: number, transcript: string): string => {
  const w = quoted(i)[k], after = behind(transcript, w), e = eyeSaid(w, after), o = i.own?.[k]?.eye ?? "NA";
  return e !== "NA" || o === "NA" || [w, ...(after.match(/[^.;\n]*\w[^.;\n]*/g)?.slice(0, 2) ?? [])].some((x) => AGAIN.test(x)) || eyeSaid(IN_EYE[o], after) !== o ? e : o;
};
/** Does this card have to ask for the eye? One sentence about an eye drop or a treatment, and no sure eye in it. */
export const asksEye = (i: Item, transcript = ""): boolean => quoted(i).length === 1 && (/^procedures/.test(i.field ?? "") ? eyeIn(i, 0, transcript) === "NA" : rxLines(i, transcript).some((x) => x.eye === "NA" && !x.oral));
export function addDictated(n: Note, i: Item, transcript = "", eye?: string): Note | null {
  const kind = i.field?.replace(/\[.*$/, ""), name = i.field?.match(/\[(.*)\]$/)?.[1] ?? "", each = ownWords(i);   // one item can show two sentences (one per eye): each becomes its own order
  if (!each.length) return null;
  if (kind === "follow_up") return withAlso({ ...n, follow_up: n.follow_up?.trim() ? n.follow_up.trim().replace(/[.;]$/, "") + "; " + each.join(" ") : each.join(" ") }, i, n);
  // A prescription line, not plan text: only the list gets the allergy check, the chart entry and the pharmacy task.
  const lines = kind === "medications" ? rxLines(i, transcript, eye) : [];
  if (lines.length) return withAlso({ ...n, medications: [...n.medications, ...lines.map((x) => ({ name: x.name, eye: x.eye, sig: x.sig }))] }, i, n, i.rx);
  if (kind === "medications") return onlyPlan(n, i, transcript, eye);
  if (kind !== "orders") return null;
  // "an order for the left eye was dictated": the draft has the other eye already and the item names the one that is missing.
  const missing = each.length === 1 ? i.message.match(/ for the (left|right) eye was dictated \("/)?.[1] : undefined;
  const type = name === "referral" ? "referral" : /a1c|blood|carotid|mri|ct scan|biopsy/.test(name) ? "test" : "imaging";
  return withAlso({ ...n, orders: [...n.orders, ...each.map((w, k) => ({ kind: type, title: title(w), eye: missing ? (missing === "left" ? "OS" : "OD") : eyeIn(i, k, transcript) }))] }, i, n);
}
/** An eye the words leave open and the physician picked goes into the plan with them. */
const andEye = (w: string, eye?: string) => eye && IN_EYE[eye] ? `${w.replace(/[.;\s]+$/, "")}, ${IN_EYE[eye]}.` : w;
/** The dictated words in the plan and nowhere else. */
const onlyPlan = (n: Note, i: Item, transcript = "", eye?: string): Note | null => {
  const e = asksEye(i, transcript) ? eye : undefined, p = withAlso(planWith(n, i, ownWords(i).filter((_, k) => !inPlan(n, quoted(i)[k], i)).map((w) => andEye(w, e))) ?? n, i, n);
  return p === n ? null : p;
};
const title = (w: string) => w.replace(/[.;\s]+$/, "");

// ---- A procedure the draft missed: done today, or still to be done? The words cannot prove it, so both are offered, each button says exactly what it
// files, and the words only decide which one stands first. Done = the procedure's code (the drug question, the treatment history and the claim follow).
const VEGF = /intravitreal|eylea|aflibercept|avastin|bevacizumab|lucentis|ranibizumab|vabysmo|faricimab/i;
const NUMBING = /\b(sub-?\s?conj\w*|sub-?\s?tenon\S*|retro-?\s?bulbar|peri-?\s?bulbar) (\w+ )?(lidocaine|xylocaine|marcaine|an(a)?esthe\w+|block)\b/gi;   // not the treatment
const PROCEDURE: [RegExp, string, string][] = [   // the app's own names (backend/app/treatments.py NAMES); more special wordings first
  [/iridotom|\blpi\b|\byag pi\b/i, "66761", "Laser iridotomy"], [/vitreolysis|retinopexy|barrier|\b(tears?|holes?|lattice)\b/i, "", ""], [/capsulotom|\byag\b/i, "66821", "YAG capsulotomy"],
  [/\bslt\b|trabeculoplasty/i, "65855", "Laser trabeculoplasty (SLT)"], [/\bprp\b|pan-?\s?retinal/i, "67228", "Panretinal laser (PRP)"], [/\b(focal|grid)\b/i, "67210", "Focal laser"],
  [/cataract (surgery|extraction)|phaco|lens replacement/i, "66984", "Cataract surgery"]];
const INJECTION: [RegExp, string, string][] = [
  [/sub-?\s?conj\w* (injection of )?(avastin|bevacizumab)|(into|under) the (sub-?\s?)?conj|sub-?\s?conjunctivally/i, "68200", "Subconjunctival injection"], [VEGF, "67028", "Intravitreal injection"],
  [/\b(lids?|eyelids?|botox|botulinum|chalazi\w+|styes?|peribulbar|periocular|forehead|brow|lesion|filler|intracameral|5-?\s?fu|bleb|fluorescein|insulin|flu|covid|vaccin\w+|b-?12|allergy|epidural|knee|shoulder|hip|back|joint|arm)\b/i, "", ""],   // not into the vitreous: no code of ours
  [/sub-?\s?conj/i, "68200", "Subconjunctival injection"], [/tenon/i, "67515", "Sub-Tenon injection"], [/retro-?\s?bulbar/i, "67500", "Retrobulbar injection"], [/inject|\bshot\b/i, "67028", "Intravitreal injection"]];
/** Which of them the item asks about: its own name decides ("prior cataract surgery, inject today" is about the injection), the words only the kind of laser or injection. */
const rowOf = (i: Item, w: string) => {
  const f = i.field ?? "", said = w.replace(NUMBING, " ").replace(/\b(prior|previous|patent|old) (\w+ )?(prp|yag|slt|lpi|iridotomy|capsulotomy|laser)\b/gi, " ");
  return /injection\]/.test(f) ? INJECTION.find(([rx]) => rx.test(said)) : /photocoag/.test(f) ? PROCEDURE.slice(0, 6).find(([rx]) => rx.test(said))
    : /yag/i.test(f) ? PROCEDURE.slice(/\byag\b[^,.;]*(iridotom|lpi|\bpi\b|vitreolysis)|(iridotom|lpi)[^,.;]*\byag\b/i.test(said) ? 0 : 2).find(([rx]) => rx.test(said)) : PROCEDURE.find(([rx]) => rx.test(f));
};
const codeOf = (i: Item, w: string) => { const p = rowOf(i, w); return p?.[1] ? { code: p[1], description: p[2] + (p[1] === "66761" && /\byag\b/i.test(w) ? " (YAG)" : "") } : null; };
// Which answer stands first. "Done" only when its own part of the sentence holds nothing but known words ("Consent signed today for cataract surgery" does not) and
// nothing in this sentence or the next one speaks against it. Neither is ever highlighted: the physician reads both.
const DID = /\b(done|did|performed|completed|injected|given|gave|administered|placed|inserted|removed|treated|lasered)\b/gi;
const PLAIN_DONE = new Set(`today now right left both eye eyes od os ou bilateral the a an in into to of for with was were is has been we i our this her his patient tolerated well without no complication
  complications difficulty incident issues problems trouble uneventfully successfully dose milligrams number first second third fourth fifth injection injections inject intravitreal laser surgery extraction peripheral selective
  panretinal photocoagulation spots shots mg ml cc fluid edema swelling dme amd wet neovascular topical anesthesia under kenalog triamcinolone macular leakage phaco phacoemulsification yag slt lpi prp punctal plug plugs lower upper lid lids foreign body retinopexy barrier focal grid tear`.split(/\s+/));
const NOT_SURE = /\b(history|hpi|instead|reschedul\w*|pending|waiting|no show|out of stock|observed|skip\w*|we will|authoriz\w*|cancel\w*|declin\w*|refus\w*|defer\w*|postpon\w*|hold|holding|held|not|\w+n't|yesterday|unable|abort\w*|if|approved|pre-?op\w*|consent signed)\b|\?/i;
const LATER = /\b(will|tomorrow|later|schedule\w*|book|order|needs?|should|recommend\w*|consider\w*|repeat|to be|going to|next (\w+day|week|month|year|visit)|(in|for) [\w-]+ (days?|weeks?|months?))\b/i;
const looksDone = (i: Item, said: string, after = ""): boolean => {
  const rx = rowOf(i, said)?.[0] ?? /laser|plugs?|foreign body/i, part = said.replace(NUMBING, " ").split(/[,;:]|\b(?:and|then|but)\b/), k = part.findIndex((x) => rx.test(x));   // "cataract surgery right eye, biometry today"
  const w = part.slice(k, k + 1 + +/^\W*(it was |was )?(done|given|performed|completed|injected|tolerated)/i.test(part[k + 1] ?? "")).join(" ").replace(WENT, " ");
  const did = w.search(DID) >= 0, now = /\b(today|now)\b/i.test(w), shot = /injection\]/.test(i.field ?? "");
  const rest = w.replace(new RegExp(`\\w*(?:${rx.source})\\w*`, "gi"), " ").replace(new RegExp(VEGF.source, "gi"), " ").replace(DID, " ").toLowerCase().match(/[a-z']+/g) ?? [];
  return (shot ? now || did && !/\b(today|now)\b/i.test(said) : did && now) && !LATER.test(w) && !NOT_SURE.test([said, ...(after.match(/[^.;\n]*\w[^.;\n]*/)?.slice(0, 1) ?? []).filter((x) => !ONLY_EYE.test(x))].join(" ")) && rest.every((x) => x.length < 2 || PLAIN_DONE.has(x) || rx.test(x));
};
const SIDE: Record<string, string[]> = { OD: ["RT"], OS: ["LT"], OU: ["50"], NA: [] }, IN_EYE: Record<string, string> = { OD: "right eye", OS: "left eye", OU: "both eyes" };
const OTHER_LATER = /,\s*(?:(?:and|then) )?(?:the )?(?:left|right|both|od|os|ou)\b[^,]*\b(?:next \w|tomorrow|in [\w-]+ (?:days?|weeks?|months?))/i;      // "SLT right eye today, left eye next month"
/** Every answer to "was dictated but is not in the draft" that files something: what the button says, and the note after the press. */
export function addWays(n: Note, i: Item, transcript = "", pick?: string): { label: string; note: Note; wait?: boolean }[] {
  if (!i.field?.startsWith("procedures")) {
    const note = addDictated(n, i, transcript, pick), plan = canPrescribe(i) ? onlyPlan(n, i, transcript, pick) : null, e = pick && asksEye(i, transcript) ? ", " + IN_EYE[pick] : "";      // a prescription, or its words in the plan: equal buttons, the physician decides
    return [...(note ? [{ label: addLabel(n, i, transcript, pick), note, ...(needsEye(i, transcript, pick) ? { wait: true } : {}) }] : []), ...(plan ? [{ label: "Add to plan text only" + e + alsoSays(n, i), note: plan }] : [])];
  }
  const each = quoted(i), first = each.map((w) => looksDone(i, w, behind(transcript, w))), out: { label: string; note: Note }[] = [];
  for (const way of each.length ? [first, first.map(() => first[0]), first.map(() => !first[0])] : []) {
    const say: string[] = []; let note: Note | null = n;
    each.forEach((w, k) => {
      const said = eyeIn(i, k, transcript), eye = said === "NA" ? pick ?? said : said, c = codeOf(i, w), own = ownWords(i)[k];
      if (!note) return;
      if (!way[k]) { note = { ...note, orders: [...note.orders, { kind: "procedure", title: title(own), eye }] }; say.push(`To be done: order, ${IN_EYE[eye] ?? "no eye given"}`); }
      else if (c) { note = sideTaken(note.billing.procedures, c.code, SIDE[eye][0] ?? "") ? note : { ...note, billing: { ...note.billing, procedures: [...note.billing.procedures, { ...c, modifiers: SIDE[eye] }] } }; say.push(`${c.description} done today, ${IN_EYE[eye] ?? "eye to choose"}`);
        if (OTHER_LATER.test(own) && !inPlan(note, own, i)) { note = planWith(note, i, [own]) ?? note; say[say.length - 1] += ` · in the plan: “${own}”`; } }
      else { note = inPlan(note, w, i) ? null : planWith(note, i, [andEye(own, said === "NA" ? pick : undefined)]); say.push("Done today: add to plan text only" + (said === "NA" && pick ? ", " + IN_EYE[pick] : "")); }
    });
    if (note) { note = withAlso(note, i, n); say[say.length - 1] += alsoSays(n, i); }
    if (note && !out.some((o) => o.label === say.join(" · "))) out.push({ label: say.join(" · "), note });
  }
  return out;
}
/** Is there nothing left to file, because the plan holds the sentence and that is all this press could add? */
export function planEnough(n: Note, i: Item): boolean {
  const each = quoted(i);
  return each.length > 0 && !alsoOf(n, i).length && each.every((w, k) => inPlan(n, w, i) || inPlan(n, ownWords(i)[k], i)) && (/^medications/.test(i.field ?? "") || /^procedures/.test(i.field ?? "") && each.every((w) => looksDone(i, w) && !codeOf(i, w)));
}
// A question about a drafted diagnosis ("diagnoses[h35.3211-od#1]"): the note without that code, or null when it is not one or is gone.
export function dropDiagnosis(n: Note, i: { field: string | null }): { note: Note; code: string } | null {
  const [, name, nth] = i.field?.match(/^diagnoses\[(.+)-[a-z]+#(\d+)\]$/) ?? [];
  let at = -1, seen = 0;
  if (name) at = n.billing.icd10_codes.findIndex((d) => `${d.code}-${d.eye}`.toLowerCase() === i.field!.slice(10, i.field!.lastIndexOf("#")) && ++seen === +nth);
  return at < 0 ? null : { code: n.billing.icd10_codes[at].code, note: { ...n, billing: { ...n.billing, icd10_codes: n.billing.icd10_codes.filter((_, j) => j !== at) } } };
}
// Every code of the visit's charges, as the claim carries them: visit, procedures with their side, and tests such as an OCT.
export const claimCodes = (b: Note["billing"]): string[] => [b.visit_code, ...b.procedures, ...(b.diagnostics ?? [])].filter((c) => c?.code).map((c) => [c.code, ...(c.modifiers ?? [])].join("-"));
export const itemId = (i: Item) => `${i.kind}:${i.field ?? "-"}`;
export const isEmpty = (v: unknown) => v == null || v === "";
export const mmss = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
export const KIND_WORDS: Record<string, string> = { uncertain: "Unclear", contradiction: "Mismatch", alert: "Safety", allergy: "Safety", unsupported: "Not dictated", laterality: "Check eye" };

export function ageOn(dob: string, on = new Date()): number | null {
  const d = /^(\d{4})-(\d{2})-(\d{2})/.exec(dob ?? "");
  if (!d) return null;
  let a = on.getFullYear() - +d[1];
  if (on.getMonth() + 1 < +d[2] || (on.getMonth() + 1 === +d[2] && on.getDate() < +d[3])) a--;
  return a;
}

// ---- Changes since the last visit -------------------------------------------------------------------------------
// Only values that exist on BOTH visits, for the SAME eye and the same kind of reading, are compared. Pressure is numeric.
// Visual acuity is shown as two values, never as a calculated change (lines of acuity are not a subtraction), and nothing
// here says "worse", "progression" or "stable": those are the physician's call.
export type Change = { label: string; eye: "OD" | "OS"; now: string; before: string; since: string; delta?: string };
type Prev = { date_of_service: string; iop_od?: number | null; iop_os?: number | null; va_sc_od?: string | null; va_sc_os?: string | null; va_cc_od?: string | null; va_cc_os?: string | null };
export function changesSince(f: Findings | null | undefined, previous: Prev[] | undefined): Change[] {
  const out: Change[] = [];
  const cur = f ?? {};
  for (const eye of ["OD", "OS"] as const) {
    const e = eye.toLowerCase();
    const iop = cur[`iop_${e}`];
    // newest earlier visit that has this value (the list is newest first)
    const pIop = (previous ?? []).find((p) => (p as any)[`iop_${e}`] != null);
    if (!isEmpty(iop) && pIop && Number.isFinite(Number(iop))) {
      const d = Number(iop) - Number((pIop as any)[`iop_${e}`]);
      out.push({ label: "IOP mmHg", eye, now: String(iop), before: String((pIop as any)[`iop_${e}`]), since: pIop.date_of_service, delta: d === 0 ? "no change" : (d > 0 ? "+" : "") + d });
    }
    for (const [k, label] of [["va_sc", "VA (uncorrected)"], ["va_cc", "VA (corrected)"]]) {   // each only against its own kind
      const va = cur[`${k}_${e}`], was = (previous ?? []).find((p) => !isEmpty((p as any)[`${k}_${e}`]));
      if (!isEmpty(va) && was && String(va) !== String((was as any)[`${k}_${e}`]))
        out.push({ label, eye, now: String(va), before: String((was as any)[`${k}_${e}`]), since: was.date_of_service });
    }
  }
  return out;
}

// The newer chart, plus follow-ups ticked on this screen that it no longer lists (another visit completed them): they are still sent with
// the signature, so the physician must be able to see and untick them.
export function newerChart(old: any, e: any, ticked: Set<string> | null | undefined) {
  const now: any[] = e.context?.recalls ?? [];
  const kept = (old?.context?.recalls ?? []).filter((r: any) => ticked?.has(r.recall_id) && !now.some((x) => x.recall_id === r.recall_id));
  return kept.length ? { ...e, context: { ...e.context, recalls: [...now, ...kept] } } : e;
}

// ---- codes the physician picks (components/encounter/Codes.tsx) ----
export type Diagnosis = Note["billing"]["icd10_codes"][number];
/** "H18.891 Corneal thinning, right eye": a code that is not on the eye list, typed with its name. The eye is what the name says. */
export function typedCode(q: string): Diagnosis | null {
  const m = q.trim().match(/^([a-z]\d[0-9a-z](?:\.[0-9a-z]{1,4})?)\s+(\S.*)$/i);
  if (!m) return null;
  const eye = (rx: RegExp) => rx.test(m[2]), od = eye(/\b(right|od)\b/i), os = eye(/\b(left|os)\b/i);
  return { code: m[1].toUpperCase(), description: m[2].trim(), eye: eye(/\b(both|bilateral|ou)\b/i) || (od && os) ? "OU" : od ? "OD" : os ? "OS" : "NA" };
}
/** Is this procedure billed for that side already? Both eyes (50) and one of them cannot stand beside each other. */
export const sideTaken = (lines: Code[], code: string, mod: string) => lines.some((p) => p.code === code && (mod === "50" || !p.modifiers.length || p.modifiers.some((m) => m === mod || m === "50")));
export const addProcedure = <T extends Pick<Note, "billing">>(n: T, c: { code: string; description: string }, mod: string): T =>
  sideTaken(n.billing.procedures, c.code, mod) ? n : { ...n, billing: { ...n.billing, procedures: [...n.billing.procedures, { ...c, modifiers: [mod] }] } };
