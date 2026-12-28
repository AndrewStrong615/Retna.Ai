// The workspace's only door to the server. Existing endpoints only, through the existing api client (which keeps the
// session, refresh and 401 handling). Nothing here is cached outside React state: no localStorage, no sessionStorage
// (apart from the access token the api client already keeps), no logging of clinical content.
import { api, claim } from "@/lib/api";
import { cannotBe, type Hours } from "@/lib/hours";
import { contentOf, diffContent, type Content, type DraftBody } from "./drafts";
import type { Then } from "./examBeside";
import type { Note, Write } from "./model";
import type { Over } from "./overTime";
import { givenToday } from "./treatments";
import { nextUrgent, waitsFirst } from "@/lib/urgent";

export const getEncounter = (id: string, background = false, once = false) => api(`/encounters/${id}`, { background, once });
export const getImaging = (patientId: string) => api(`/patients/${patientId}/imaging`);
/** keep: the saved note on the screen: what the physician changed in it stays (backend/app/additions.py, keep), and the answer's `kept` is the note with the new words in it.
 *  told: the sentences in it that were pressed at the visit assistant (backend/app/told.py). The answer's `transcript`, if any, is what counts as dictated from now on. */
export const structure = (id: string, transcript: string, told: string[] = [], keep?: number, chart_ok: string[] = [], known?: number) => api<Note & { transcript?: string; kept?: DraftBody }>(`/encounters/${id}/process`, { body: { transcript, chart_ok, known, ...(told.length && { told }), ...(keep && { working_revision: keep }) } });
/** What a press on an instruction files, worked out by the server from its words. No rows = it is read like dictated words. Stores nothing. */
export type FiledRow = { list: "orders"; kind: string; title: string; eye: string } | { list: "medications"; name: string; eye: string; sig: string } | { list: "follow_up" | "plan"; text: string };
export type ToldRow = { label: string; there: boolean } & FiledRow;
/** A fact about the patient (backend/app/told_facts.py): does the drug check read it, what a press would put on a list, and what stands there already. Stores nothing. */
export type FactRow = { list: "allergies"; substance: string; reaction: string | null; label: string; /** as it was misspelled */ written?: string; /** nobody can be sure which drug was meant: a button of its own */ ask?: boolean } | { list: "problems"; description: string; label: string };
export const factOf = (id: string, words: string) => api<{ counts: boolean; /** the names today's drug checks look for because of these words */ reads: string[]; rows: FactRow[]; there: string[]; /** an allergy in it that the drug checks cannot read */ unread?: string[]; /** about his medicines and nothing else: the lines of the box "What he takes" it makes (backend/app/told_meds.py) */ meds?: string[] | null }>(`/encounters/${id}/fact`, { body: { words } });
// What the patient really takes, against the medication list (backend/app/told_meds.py; components/encounter/Takes.tsx). It stores nothing.
export type TakesRow = { id: string; kind: "add" | "off" | "use" | "again" | "named"; said: string; label: string; why: string; med_id: string | null; name: string | null; eye: string | null; sig: string | null; ask_eye: boolean; take_off: boolean; task: boolean; by?: "said" | "plan"; warn?: string[] };
export const saidMeds = (id: string, body: string) => api<{ lines: TakesRow[] }>(`/encounters/${id}/said-meds`, { body: JSON.parse(body) });
export const told = (id: string, words: string, note: Note | null, said_after = "") => api<{ rows: ToldRow[] }>(`/encounters/${id}/told`, { body: { words, said_after, ...(note && { medications: note.medications, orders: note.orders, follow_up: note.follow_up, plan_text: note.findings.plan_text ?? null }) } });
// A doctor's own plans (backend/app/own_plans.py; lib/assistant/useOwnPlans.ts is the only caller). Keep and use store nothing: only save, rename and remove do.
const ofNote = (n: Note | null) => (n ? { medications: n.medications, orders: n.orders, follow_up: n.follow_up, plan_text: n.findings.plan_text ?? null, assessment_text: n.findings.assessment_text ?? null } : {});
/** One row as it is kept: the words, never an eye. */
export type KeptRow = { list: "medications" | "orders" | "follow_up" | "plan"; kind?: string; title?: string; name?: string; sig?: string; text?: string; eyed?: boolean };
type Out = { label: string; why: string }[];
export type KeepPlan = { rows: (KeptRow & { label: string; tick: boolean; /** words that may be about this patient: the row is not ticked */ new?: string[] })[]; left: Out };
/** A plan beside this patient. told: what goes into the note's `told` with the row; said: a sentence of today about the same thing. */
export type UsePlan = { name: string; eyed: boolean; eye: string | null; rows: { row: FiledRow; label: string; told: string; tick: boolean; said: string | null; tips: string[] }[]; out: Out; /** what else was said today and may speak against it */ also: string[] };
export const ownPlans = () => api<{ plan_id: string; name: string; eyed: boolean; rows: string[] }[]>("/own-plans");
export const keepPlan = (id: string, n: Note) => api<KeepPlan>(`/encounters/${id}/keep-plan`, { body: ofNote(n) });
export const usePlan = (id: string, plan_id: string, eye: string | null, n: Note | null, transcript: string) => api<UsePlan>(`/encounters/${id}/use-plan`, { body: { plan_id, eye, ...ofNote(n), ...(transcript.trim() && { transcript }) } });
export const savePlan = (encounter_id: string, name: string, rows: KeptRow[], replaces?: string) => api<{ plan_id: string; name: string }>("/own-plans", { body: { encounter_id, name, rows, ...(replaces && { replaces }) } });
export const renamePlan = (plan_id: string, name: string) => api<{ name: string }>(`/own-plans/${plan_id}/rename`, { body: { name } });
export const removePlan = (plan_id: string) => api(`/own-plans/${plan_id}/remove`, { body: {} });
// A correction of the finished note, worked out from its words (backend/app/corrections.py): what one press would change in the note on the screen. Nothing found = no known correction. Stores nothing.
/** set: the parts of the note as they stand after the press. settles: the questions which the change itself raises, "field" or "field[|words the question holds". */
export type Fix = { what: string; was: string; now: string | null; plan: { was: string; now: string | null } | null; notes: string[]; settles: string[];
  set: { findings?: Note["findings"]; orders?: Note["orders"]; medications?: Note["medications"]; follow_up?: string | null; icd10_codes?: Note["billing"]["icd10_codes"] } };
export type Correction = { say: string; rows: Fix[] };
export const correct = (id: string, words: string, note: Note) => api<{ found: Correction[] }>(`/encounters/${id}/correct`, { body: { words, note: contentOf(note, []) } });
// ICD-10 codes by words, or the best matches for the assessment (backend/app/diagnosis_search.py). Offers only: nothing is stored.
// problems = the patient's problem list: today's assessment names no stage, the list does, then that code stands first (on_list = the codes that came from there).
type Dx = Note["billing"]["icd10_codes"][number];
export const diagnosisCodes = (q: string, assessment: string, problems: Dx[] = []) => api<{ codes: Dx[]; named: number; on_list?: string[] }>("/diagnosis-codes", { body: { q: q.slice(0, 200), assessment: assessment.slice(0, 20000), problems } });
// Dictated words that are in no note yet (backend/app/spoken_words.py; lib/encounter/useSpokenWords.ts is the only caller)
export type Kept = { words: string; draft_version: number; revision: number; saved_at: string | null };
const soon = () => AbortSignal.timeout(10_000);   // a save that never answers is a failed one: the screen says so and tries again
export const keptWords = (id: string, background = false) => api<Kept>(`/encounters/${id}/spoken-words`, { background, signal: soon() });
export const keepWords = (id: string, body: { words: string; draft_version: number; expected_revision: number; known?: number }, background = false) => api<{ revision: number; saved_at: string | null }>(`/encounters/${id}/spoken-words`, { method: "PUT", body, background, own: 10_000 });
// Dictated into the wrong chart (backend/app/wrong_chart.py; lib/encounter/useWrongChart.ts is the only caller)
// known: the revision of the kept words when this page was loaded (useSpokenWords.ts): only a text older than a move is searched for words that were moved away.
/** What was said that speaks of somebody else. at: where its sentence begins in the text, counted in characters as the server counts them. */
export type Mark = { id: string; kind: "name" | "age" | "birthday" | "said" | /** moved from here to another visit before */ "moved"; quote: string; at: number };
export type Whither = { visits: { encounter_id: string; first_name: string; last_name: string; dob: string; age: number; chief_complaint: string | null; note_started: boolean; recorded: boolean; signed: boolean; named: boolean }[];
  /** the name that was said, when none of these visits is theirs */ missing: string | null; marks: Mark[]; note: boolean; /** what becomes of that note when the words from `at` on are moved; only = its sentences that stand in the box no more, both = its findings that are moved as well */ whose_note: WhoseNote[]; recorded: boolean; /** what this physician did on this chart since the visit was opened */ entered: Entered[]; /** sentences told to the note alone: they stand in no dictation */ pressed: string[] };
export type WhoseNote = { at: number; note: "goes" | "stays" | "ask"; only: string; both: string };
export type Entered = { kind: "allergies" | "problems" | "medications" | "next-time" | "treatments" | "target" | "read" | "asked" | "off" | "lenses" | "reminder" | "use"; id: string; text: string; /** use: the words on the line of the medication list */ words?: string };
export const whose = (id: string, text: string, known?: number) => api<{ marks: Mark[] }>(`/encounters/${id}/whose`, { body: { text, known }, background: true, once: true });
export const whereTo = (id: string, text: string, named = "", known?: number) => api<Whither>(`/encounters/${id}/move-words`, { body: { text, known, ...(named && { named }) } });
export const moveWords = (id: string, body: { text: string; start: number; to: string; expected_revision: number; draft_version: number; known?: number; note: "stays" | "goes" | null; leave_out: boolean }) => api<{ to: string; words: string; note_gone: boolean }>(`/encounters/${id}/move`, { body });
const WRONG = "Entered in the wrong chart";
export const takeOff = (x: Entered, encounter_id: string): Promise<unknown> => (x.kind === "next-time" ? pressNext(x.id, "take back", encounter_id) : x.kind === "reminder" ? keepThing(encounter_id, { kind: "reminder", item: x.id, done: true })
  : x.kind === "problems" ? api(`/problems/${x.id}/end`, { body: { outcome: "mistake", reason: WRONG } }) : x.kind === "medications" ? api(`/medications/${x.id}/stop`, { body: { reason: WRONG, mistake: true } }) : x.kind === "use" ? api(`/medications/${x.id}/use`, { body: { kind: null, words: null, seen: x.words, encounter_id } }) : api(`/${x.kind}/${x.id}/remove`, { body: { reason: WRONG } }));
// What the visit assistant keeps for an open visit (backend/app/assistant_kept.py; lib/assistant/useKept.ts is the only caller)
export type Thing = { kind: "reminder"; item: string; text: string; done?: false } | { kind: "reminder"; item: string; done: true } | { kind: "seen"; item: string };
/** Kept for the patient's next visit, word for word (backend/app/next_time.py). `place`, on a visit's page: said or put off earlier | said here | put off here | ended here. */
export type NextTime = { next_id: string; encounter_id: string; words: string; said_on: string; visit_status: string; by: string; written_at: string; again_on: string | null; ended_on: string | null; ended_by_name: string | null; end_kind: string | null; place?: "now" | "kept" | "later" | "done" };
export const keepNext = (id: string, next_id: string, words: string) => api<{ next_time: NextTime[] }>(`/encounters/${id}/next-time`, { body: { next_id, words } });
export const pressNext = (next_id: string, act: "done" | "open" | "again" | "take back", encounter_id: string | null) => api<{ next_time: NextTime[] }>(`/next-time/${next_id}`, { body: { do: act, encounter_id } });
export const keptThings = (id: string) => api<{ reminders: { item: string; text: string }[]; seen: string[] }>(`/encounters/${id}/assistant-kept`, { background: true, once: true, signal: soon() });
export const keepThing = (id: string, body: Thing) => api<{ kept: boolean }>(`/encounters/${id}/assistant-kept`, { method: "PUT", body, own: 8000 });
type Service = { code: string; description: string };
export type BillingCodes = { visit: Service[]; procedures: Service[]; tests: Service[] };
export const billingCodes = () => api<BillingCodes>("/billing-codes");
// What was said against the chart, while dictating (backend/app/listen.py; lib/assistant/useListening.ts is the only caller). about: the eye and the thing; said: today's words, "" for a drug.
// kind "leaving": nothing that differs, but still open while the patient is here (backend/app/before_leaving.py)
export type Fact = { id: string; about: string; said: string; file: string; on: string | null; kind?: "leaving"; /** one line about several things: "Seen" is kept for each of them */ parts?: string[] };
// A question in the doctor's own words, answered with the entries of this patient's own record (backend/app/look_up.py). marks: where the words of the question stand in the text.
export type Entry = { on: string | null; title: string; text: string; marks: [number, number][]; other: boolean };
/** Worked out of this patient's own measurements (backend/app/worked_out.py): numbers with their days, above the entries. star: one stands in a note that was corrected later. */
export type Worked = { eyes: { eye: "OD" | "OS"; blocks: { title: string; lines: string[] }[] }[]; of: "iop" | "va" | null; star: boolean };
/** "Can she take Diamox?", "Which pressure drops are left?" (backend/app/may_have.py): the label check of a prescription and what the chart says about earlier use. Never "yes", never "safe". */
export type May = { kinds: boolean; eye: "OD" | "OS" | "OU" | null; rows: { title: string; members: string; ask: string | null; warnings: { level: "stop" | "info"; text: string }[]; had: string[]; kin: string[]; named: string | null; allergies_only?: boolean }[];
  empty: string[]; /** heard in this visit, on no list, and compared as well */ said?: string[]; compared: { allergies: string[]; problems: string[] }; unread: { allergies: string[]; problems: string[]; medications: string[] } };
/** "Catch me up", "What is still open?" (backend/app/story.py): the rows of the chart by eye and by day. Events: newest first, `until` when it is a stretch. */
export type StoryPart = { problems: string[]; medicines: string[]; events: { on: string; until: string | null; text: string }[]; quiet: string };
export type Story = { only_open: boolean; only: "OD" | "OS" | null; eyes: (StoryPart & { eye: "OD" | "OS"; measured: string[]; target: string | null })[]; rest: StoryPart | null; allergies: string[]; visits: string[]; scans: string[]; open: string[]; star: boolean };
/** Small questions about the patient (backend/app/who.py): always the same card, the line that was asked for first. */
export type Who = { asked: string; rows: { key: string; title: string; text: string }[] };
/** "What changed since the last visit?" (backend/app/since.py): the rows of the chart with a day after it. `last` = there is one day it is counted from. */
export type Since = { title: string; notes: string[]; eyes: { eye: "OD" | "OS"; lines: string[] }[]; groups: { title: string; rows: { on: string; text: string }[]; more: number }[]; star: boolean; last: boolean };
/** Every row of a kind ("any calls?", "next appointment?"): backend/app/kinds.py. `none` = what an empty list means. */
export type Kind = { key: string; title: string; rows: { on: string | null; title: string; text: string }[]; more: number; none: string | null; notes: string[] };
/** The answer in a line or a few (backend/app/short_answer.py). say: the same for the voice, "d:2026-11-07" = a date. today: this visit's own numbers belong beside it, `first`: before it. over: one box of the exam over the visits. open: what was found stays unfolded below. */
export type Short = { lines: string[]; say: string[] | null; today: "iop" | "va" | "both" | null; eye: "OD" | "OS" | null; first: boolean; over: { title: string; rows: { on: string; eye: "OD" | "OS"; text: string; corrected: string }[] } | null; open: boolean };
export type Look = { beside?: Then | null; short?: Short | null; kind?: Kind | null; at_hand?: { problems: string[]; medicines: string[]; allergies: string[] } | null; since?: Since | null; last?: { asked: number; of: number } | null; worked?: Worked | null; may?: May | null; story?: Story | null; who?: Who | null; read_as: { said: string; as: string }[]; looked_for: string[]; period: [string | null, string | null] | null; missing: string[]; apart?: boolean; partly: number; dropped: string[]; count: string | null; chart: Entry[];
  visits: { on: string; encounter_id: string; lines: Entry[]; corrections: { on: string; text: string; marks: [number, number][] }[] }[]; more: { chart: number; visits: number }; searched: { visits: number; since: string | null; unsigned: string[] } };
/** Where a question is asked: in an open visit, or (no encounter_id) on the patient's chart, beside a call, on a signed visit (backend/app/ask_chart.py). */
export type Where = { encounter_id: string | null; patient_id: string };
const at = (w: Where) => (w.encounter_id ? `/encounters/${w.encounter_id}` : `/patients/${w.patient_id}`);
export const askChart = (patientId: string) => api<any>(`/patients/${patientId}/ask`);
/** `here`: what was said in this visit so far, for the check of a drug. Beside a visit there is none. */
export const lookUp = (w: Where, question: string, here?: { transcript: string; told: string[] }) => api<Look>(`${at(w)}/look-up`, { body: { question, ...(w.encounter_id && here) } });
// One eye over the years (backend/app/over_time.py; lib/encounter/overTime.ts arranges it)
export const overTime = (w: Where) => api<Over>(`${at(w)}/over-time`);
/** Allergies and diseases said today that no list holds, and allergies the drug checks cannot read (backend/app/said_risks.py, names). */
export type SaidToday = { allergies: string[]; problems: string[]; unread: string[] };
export const listen = (id: string, body: string) => api<{ facts: Fact[]; said?: SaidToday }>(`/encounters/${id}/listen`, { body: JSON.parse(body), background: true, once: true });
// What is different since the last visit, before the doctor walks in (backend/app/recap.py; components/encounter/Recap.tsx). quote: what was said in a call.
export type RecapLine = { kind: "pressure" | "call" | "missed" | "added" | "watch"; eye: "OD" | "OS" | null; text: string; quote: string | null };
export const recap = (id: string) => api<{ since: string | null; lines: RecapLine[] }>(`/encounters/${id}/recap`, { background: true });
export const checkMeds = (id: string, n: Note) => api<Note["alerts"]>(`/encounters/${id}/check-meds`, { body: { medications: n.medications, ...givenToday(n), ...(n.told?.length ? { told: n.told } : {}) } });
// What signing will do to the patient's medication list, and what only the physician can say (backend/app/med_list.py). Saves nothing.
export type MedList = { shown: string[]; changes: { from: string | null; to: string }[]; questions: { med_id: string; label: string; eye: string; why: string }[];
  same: string[]; refills?: string[] /* lines of the list ordered once more from the pharmacy */; unclear: string[]; others: { med_id: string; label: string; eye: string }[]; letters?: Letter[]; papers?: Paper[]; glasses?: GlassesOffer | null;
  returns?: { due_on: string; late_after: string }[]; cannotBe?: string[];   // the return visits signing books; what is wrong with them while the patient is still here
  not_prescribed?: Write[]; check?: TakesRow[] };   // drugs the plan tells the patient to use and nothing prescribes
// The glasses numbers signing can make a prescription of (backend/app/glasses.py), and the eyes whose number only the technician has written. null: none for both eyes.
export type GlassesOffer = { od: string; os: string; technician: string[] };
export type GlassesSeen = { od: string; os: string; on: boolean | null };      // on: write it, none today, not answered
// A letter signing writes (backend/app/letters.py): the note asks for it (`said`), only the dictation does, or it is the first one to a new referring doctor. `off`: only if the physician puts it on. The public demo has none.
export type Letter = { key: string; label: string; name: string | null; said: string | null; off: boolean; why: "note" | "dictation" | "new" };
export type LettersSeen = { shown: string[]; on: string[] };
// A note for work or school, or the facts for the insurer (backend/app/papers.py). `need`: nobody has said it. `says`: what will stand on it. `blocked`: why no sheet can be made yet.
export type Paper = { key: string; label: string; says: string | null; said: string | null; need: "days" | "eye" | null; doubt: string | null; heard: boolean; off: boolean; why: "note" | "dictation"; blocked: string | null };
export type PaperChoice = { key: string; days?: "dates" | "visit only"; starts?: string; ends?: string; eye?: "OD" | "OS" | "OU" };
export type PapersSeen = { shown: string[]; on: PaperChoice[] };
export type MedListSeen = { shown: string[]; answers: { med_id: string; stop: boolean; eye: "OD" | "OS" | null }[]; unclear_settled: boolean };
const medLines = (id: string, n: Note) => api<MedList>(`/encounters/${id}/medication-list`, { body: { medications: n.medications, assessment_text: n.findings.assessment_text ?? null, plan_text: n.findings.plan_text ?? null, follow_up: n.follow_up ?? null, orders: n.orders, refraction_od: n.findings.refraction_od || null, refraction_os: n.findings.refraction_os || null, ...(n.told?.length && { told: n.told }) } });
// With it: is the clinic closed, or this physician away, when the patient is wanted back? Looked up beside it and never waited for longer than 3 seconds.
export async function medList(id: string, n: Note, me: string): Promise<MedList> {
  const soon = <T,>(path: string) => Promise.race([api<T>(path), new Promise<null>((r) => setTimeout(() => r(null), 3000))]).catch(() => null);
  const [x, h, doctors] = await Promise.all([medLines(id, n), soon<Hours>("/clinic/hours"), soon<{ user_id: string; full_name: string }[]>("/providers")]);
  const today = new Date().toLocaleDateString("en-CA");
  return { ...x, cannotBe: h ? (x.returns ?? []).map((r) => cannotBe(h, r.due_on, r.late_after, today, me, doctors ?? [])).filter(Boolean)
    : x.returns?.length ? ["Could not check whether the clinic is open then."] : [] };
}
export const sign = (id: string, body: unknown) => api(`/encounters/${id}/sign`, { body, own: 60000 });
// A signature whose answer never arrived (no connection, or a gateway or server error) may still have been stored. Ask, giving a slow server a
// moment: "signed", "cancelled", "open" (nothing signed) or "unknown" (the server does not answer). A visit can only be signed once, so signing again is safe.
export const lostAnswer = (x: any) => !x?.status || x.status >= 500;
export async function afterLostAnswer(id: string, tries = 3): Promise<"signed" | "cancelled" | "open" | "unknown"> {
  let seen: "open" | "unknown" = "unknown";
  for (let k = 0; k < tries; k++) {
    if (k) await new Promise((r) => setTimeout(r, 1500));
    try { const { status } = await getEncounter(id, false, true); if (["signed", "billed"].includes(status)) return "signed"; if (status === "cancelled") return "cancelled"; seen = "open"; } catch { seen = "unknown"; }
  }
  return seen;
}
export const LOST = {
  signed: "The connection dropped before the answer arrived, but the server has the signed note: it is shown on this page.",
  cancelled: "This visit was cancelled meanwhile, so it cannot be signed. Your note is still on this screen.",
  open: "No signature on the server so far: the visit is still open there. Your note is still on this screen. Sign again: a visit can only be signed once.",
  unknown: "The connection was lost while signing, so it is not known yet whether this visit was signed. Your note is still on this screen. Signing again is safe: a visit can only be signed once." };
// The signed note holds what was sent. Whatever was changed on the screen after that is named, never dropped silently.
export const signedText = (sent: Content | null, now: Content | null) => {
  const later = sent && now ? diffContent(now, sent) : [];
  return LOST.signed + (later.length ? ` It does NOT hold what you changed afterwards: ${later.map((d) => `${d.field} (“${d.mine || "removed"}”)`).join("; ")}. Add it as an amendment.` : "");
};
export const setGlasses = (id: string, body: { od?: string; os?: string; withdrawn?: boolean; reason: string; was: string | null; note_version: number }) => api(`/encounters/${id}/glasses`, { body });
export const amend = (id: string, text: string) => api(`/encounters/${id}/amend`, { body: { text } });
// After signing: the physician's own urgent patient first, wherever they are in the clinic (as on Today and in the sidebar), then whoever is ready.
export const nextReady = (not: string) => api<any[]>("/encounters").then((all) => {
  const rs = all.filter((e) => e.encounter_id !== not && !e.left_unseen && !["signed", "billed"].includes(e.status));
  return nextUrgent(rs, claim("sub")) ?? rs.find((e) => e.intake_done_at && !waitsFirst(e)) ?? rs.find((e) => e.intake_done_at) ?? null;
});

// Saving the physician's edits on the server (physician-draft routes) lives in ./drafts.ts; it is detected at run time, not assumed.
