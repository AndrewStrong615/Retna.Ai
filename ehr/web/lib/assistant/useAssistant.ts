"use client";
// The assistant beside the doctor, step 1: a question said during the dictation is answered from this patient's chart, on the screen and, if chosen, aloud.
// It reads what the page has already, writes nothing and signs nothing. The dictation hands every finished passage to `take` before it is written down.
import { useCallback, useEffect, useRef, useState } from "react";
import { deviceTime, KINDS, when } from "@/components/Imaging";
import { api, claim, DEMO, errText, leaveTo } from "@/lib/api";
import { askBeforeLeaving, dialogOpen } from "@/lib/keys";
import { getImaging, keepNext, lookUp, overTime, pressNext, told as whatItFiles, type Look, type NextTime, type SaidToday, type TakesRow } from "@/lib/encounter/adapter";
import { ASSISTANT_ENABLED } from "@/lib/encounter/flag";
import { lately, todaysLine, type Over, type Measure } from "@/lib/encounter/overTime";
import type { useEncounter } from "@/lib/encounter/useEncounter";
import { changedSince, saidSince, stands } from "@/lib/encounter/model";
import { dateWords } from "@/lib/time";
import { aboutNext, plain } from "./next";
import { asDictated, instructions, spokenTo, stillAsks, withEye, cannot, type Doing, type Side } from "./doing";
import { answer, heardSoFar, shortClips, type Answer, type Clip, unsure } from "./answer";
import { allPassed, asksIn, bare, eyeAlone, freely, hangs, other, plainly, plainPassed, questions, replied, unclear, valueFirst, without, type Ask, type Found } from "./ask";
import { beside, facts as factsIn, ofAllergy, takesBack, type Fact } from "./facts";
import { besideLine, notCompared } from "@/lib/encounter/examBeside";
import { fromNote, ofNote, todayHolds, type Today } from "./note";
import { findingIn, heard, joined, otherEye } from "./press";
import { scansFor, type Scan } from "./records";
import { ownIn } from "./ownPlans";
import { wrongChart } from "./wrongChart";
import { reminder } from "./remind";
import { isInjection, type Given } from "../encounter/treatments";
import { askClinic, clinicAsk, type Clinic, type ClinicAsk } from "./clinic";
import { useKept } from "./useKept";
import { useFacts } from "./useFacts";
import { useAnswers } from "./useAnswers";
import { useOwnPlans } from "./useOwnPlans";
import { useListening } from "./useListening";
import { known, Voice, type Playing } from "./voice";

export type Mode = "off" | "screen" | "aloud";
// per person: the patient hears an answer, so the next doctor at a shared tablet chooses for themselves
const key = () => `aetheris.assistant.${claim("sub") ?? ""}`;
/** What this person chose on this device. */
export const modeOf = (): Mode => { try { const m = localStorage.getItem(key()); return m === "screen" || m === "aloud" ? m : "off"; } catch { return "off"; } };
export type Asked = { id: number; words: string; what: Ask["what"]; lines: string[]; /** what today's note says about it (note.ts), above the record */ today?: string[]; back?: boolean; pressed?: boolean; voice?: boolean };
/** What stays in the text, and why the page speaks of it. q: it can still be answered, and then comes out of the text. */
export type Left = { words: string; why: "unknown" | "went on" | "part" | "value" | "answered" | "eye" | "hand"; q?: Found; also?: string[] } | null;
export type Sheet = { show: NonNullable<Answer["show"]> | "found" | "clinic"; eye: "OD" | "OS" | null; clinic?: Clinic; n?: number; scans?: Scan[]; err?: string; asked?: string; look?: Look; over?: Over } | null;
/** What can be turned to the patient: their own numbers and pictures. Notes, lists and answers are the doctor's. */
export function notFaced(s: Sheet, enc: any): string | null {
  if (!enc?.encounter_id) return "The page for the patient opens in their visit.";      // on the chart or beside a phone call nobody sits there
  const doubt = unsure(enc); if (doubt) return `Not shown to the patient. ${doubt}`;
  if (!s || s.err || !(s.over || (["oct", "photo", "field"].includes(s.show) && s.scans?.length))) return "Nothing is open that can be shown to the patient. Ask for the pressure, the vision or a scan first.";
  return s.scans?.some((x) => x.imgs.some((i: any) => i.identity_check === "mismatch_confirmed")) ? "Not shown to the patient: a picture's file named somebody else. Please look at it first." : null;
}
export const canFace = (s: Sheet, enc: any) => !notFaced(s, enc);
/** n: every turning is a page of its own. upto, left: what had been asked and not understood by then. */
export type Facing = (NonNullable<Sheet> & { n: number; upto: number; left: Left }) | null;
/** What the dictation needs of it (lib/useDictation.ts). `free` is the dictation's answer to "may you speak now": is nobody else speaking? */
export type Assist = { on: () => boolean; take: (text: string, waits: boolean, fresh: boolean, began: number) => string; early: (text: string) => void; /** these words, said now, answer what the page asks */ awaits: (text: string) => boolean; heard: (text: string, live: boolean, part: boolean) => string; sorry: (why: string) => void; hushed: (words: string) => boolean; playing: () => Playing | null; echoed: () => void; begin: () => void; hush: () => void; free: { current: () => boolean } };

/** What "and the left eye?" may mean, and how that is written when the question becomes a label ("20 today." came behind it). */
const SIDED: Partial<Record<Ask["what"], string>> = { pressure: "last pressure", highest: "highest pressure", target: "target pressure", vision: "last vision", injection: "last injection", before: "injection check", thickness: "corneal thickness", pressures: "pressure history", visions: "vision history", oct: "last OCT", photo: "last photo", field: "last visual field" };
const ELSEWHERE = "That belongs to an open visit. Nothing was written or ordered here.";
/** A question about the doctor's own day (clinic.ts), typed where no visit is open. Null: about this patient, answered as ever. */
export function forClinic(words: string): ClinicAsk | null {
  const t = bare(words); if (instructions(t).does.length || cannot(t)) return null;
  const { asks, rest } = heard(words.trim(), false); return !rest.trim() && asks.length < 2 && (!asks.length || (asks[0].what === "free" && !asks[0].ask)) ? clinicAsk(t) : null;
}
export const lookAtClinic = (ask: ClinicAsk, here: string | null, page = false) => askClinic(ask, (path) => api(path), { me: claim("sub") ?? "", here, page, demo: DEMO });
/** Typed, "next patient" and "open the schedule" are done at once, by the page's own way of leaving. Said or pressed, they wait for a press: a misheard word must not leave a patient. */
export const goesBy = (ask: ClinicAsk, c: Clinic) => (ask.go && c.by && c.go) || null;
/** Called when "next patient" is asked: true while nothing was pressed or typed since. A slow answer never takes the page away from under the next question; its button is there. */
export const untouched = () => {
  let still = true; const stop = () => { still = false; off(); }, on = ["keydown", "pointerdown", "input"], off = () => on.forEach((e) => removeEventListener(e, stop, true)), t = setTimeout(stop, 4000);
  setTimeout(() => still && on.forEach((e) => addEventListener(e, stop, true)));      // not the press that asked
  return () => { const is = still; stop(); clearTimeout(t); return is; };
};
/** Not a question and no reminder: only then is the server asked whether it corrects the note. */
export const mayFix = (t: string) => !!t.trim() && !/\?\s*$/.test(t) && !/^\s*(?:what|when|which|how|who|whose|why|where|did|does|do|is|are|was|were|has|have|had|can|could|would|should|any|show|last|remind|catch|open|close|read)\b/i.test(t);
const LOOKING = "Looking for it…", HERE: Ask["what"][] = ["remind", "today", "missing"];      // HERE: about the visit on the screen, so not asked on the chart (AskChart.tsx)
const EYE: Record<string, string> = { OD: "right eye", OS: "left eye", OU: "both eyes", NA: "eye not recorded" };
/** What the look-up found, in one line. "Nothing" is said of the words, never of the patient. */
export const foundLine = (l: Look, w: { enc: any; note: { findings: Record<string, any> } | null }) => {
  const c = l.chart.length + l.more.chart, v = l.visits.length + l.more.visits, n = (k: number, one: string, more: string) => (k ? `${k} ${k === 1 ? one : more}` : "");
  if (l.story) return l.story.only_open ? `On the screen: ${l.story.open.length ? `${l.story.open.length} open ${l.story.open.length === 1 ? "thing" : "things"}` : "no open care item found in this record"}.` : "On the screen: this patient’s record on one page.";
  if (l.who) return `${l.who.rows[0].title}: ${l.who.rows[0].text}`;
  if (l.beside && !l.since) return besideLine(l.beside, notCompared(w.enc, w.note?.findings ?? null), dateWords);
  if (l.since) return `On the screen: ${l.since.title[0].toLowerCase()}${l.since.title.slice(1)}.`;
  if (l.kind) return l.kind.none ?? `On the screen: ${l.kind.title[0].toLowerCase()}${l.kind.title.slice(1)}.`;
  if (l.last) return `On the screen: ${l.visits.length ? `the last ${l.visits.length === 1 ? "signed visit" : `${l.visits.length} signed visits`}` : "no signed visit yet"}.`;
  if (l.may) return "On the screen: what this chart and the drug labels say.";
  if (l.worked) return "On the screen: worked out of the signed visits.";
  return c || v ? `On the screen: ${[n(c, "entry on the chart", "entries on the chart"), n(v, "visit", "visits")].filter(Boolean).join(", ")}.` : l.at_hand ? "No entry holds these words. The lists are on the screen." : "No entry holds these words.";
};
const TAKEN = "Taken back. Nothing was written down.";
const NOT_KEPT = "Taken back. Nothing is kept for the next visit.";
export const takenOn = (s: Scan["s"]) => when(s.study_at) ?? deviceTime(s.study_local) ?? "date not recorded";
/** An instruction that was understood. `typed`: it stands nowhere else yet and waits for its press. Otherwise it was dictated, stands in the text already, and only its eye is missing. */
export type Prepared = Doing & { id: number; visit: string; typed: boolean; /** what the press files, in the server's words */ files?: string; busy?: boolean; /** next: the number under which it is kept */ key?: string; /** told about the patient, only words: the next one joins it */ fact?: boolean; /** a press got no answer: it may be stored */ tried?: boolean; tip?: string };
const same = (a: string, b: string) => a.toLowerCase() === b.toLowerCase();
export const titleOf = (x: Scan) => `${KINDS[x.s.kind] ?? x.s.kind}, ${EYE[x.eye]}, ${takenOn(x.s)}`;

const notKept = (text: string) => `Reminder: “${text}”. This visit was closed in another window: it stands on this page only, and is gone when you leave it.`;

const SILENT = "The microphone hears the assistant's voice, so it is silent for the rest of this visit. An earbud solves that. Answers stay on the screen.";
/** What was said today about his medicines and is not so on the list (useTakes.ts), for a question about them: "Is he on tamsulosin?", "What is he taking?" */
const saidOf = (rows: TakesRow[], q: { what: Ask["what"]; words: string }) => {
  const every = q.what === "medicines" || (q.what === "free" && /\b(?:taking|medicines?|medications?|meds|drops|drugs|pills)\b/i.test(q.words)), names = (r: TakesRow) => (r.name ?? r.label).toLowerCase().split(/[^a-z]+/).filter((x) => x.length > 4 && !["right", "both", "eyes"].includes(x));
  return [...new Set(rows.filter((r) => every || (q.what === "free" && names(r).some((x) => q.words.toLowerCase().includes(x)))).map((r) => `Said today, ${r.kind === "add" ? "not on the list yet" : "the list is not changed yet"}: “${r.said}”`))];
};
export function useAssistant(w: ReturnType<typeof useEncounter>, takes: TakesRow[] = []) {
  const can = ASSISTANT_ENABLED && w.open && w.provider && !w.fromRecording;
  const [mode, setModeState] = useState<Mode>("off");
  useEffect(() => { setModeState(modeOf()); }, []);
  const [asked, setAsked] = useState<Asked[]>([]), [left, setLeft] = useState<Left>(null), [sheet, setSheet] = useState<Sheet>(null), [note, setNote] = useState(""), [said, setSaid] = useState("");
  // put on the list or taken back meanwhile: an answer that still stands on the page does not go on saying so
  useEffect(() => { const so = saidOf(takes, { what: "medicines", words: "" }), over = (l: string) => /^Said today, (?:not on the list yet|the list is not changed yet): /.test(l) && !so.includes(l); setAsked((a) => (a.some((x) => x.today?.some(over)) ? a.map((x) => { const t = x.today?.filter((l) => !over(l)); return { ...x, today: t?.length ? t : undefined }; }) : a)); }, [takes]);
  const kept = useKept(w.enc?.encounter_id, ASSISTANT_ENABLED && w.open && w.provider && w.enc?.provider_id === claim("sub"));      // also while it is turned off: a promise still stands
  // the server says so only when the first one is sent: what was promised a moment ago is taken back
  useEffect(() => { if (kept.closed) setAsked((a) => a.map((x) => (x.what === "remind" && x.lines[0]?.startsWith("Reminder: “") ? { ...x, lines: [notKept(x.lines[0].slice(11, x.lines[0].indexOf("”")))] } : x))); }, [kept.closed]);
  const [ready, setReady] = useState<Prepared[]>([]);
  const answers = useAnswers(w, can && mode !== "off", () => speak(["look"], true)), answer1 = useRef(answers); answer1.current = answers;
  /** Taken as an answer to the question of the note that is asked, or it asks the next one (useAnswers.ts): what stands over the note goes away. */
  const answered = (words: string, how: "typed" | "said" | "pressed", began = 0) => { if (!answer1.current.hear(words, how, began)) return false; statements.past(); drop(); setSheet(null); setLeft(null); tell(""); turn.current++; return true; };
  const own = useOwnPlans(w, can && mode !== "off"), owned = useRef(own); owned.current = own;
  /** "My dry eye plan", "save this plan as ...": opens the card of the doctor's own plans (ownPlans.ts). Gives back what else was said, or null: nothing of the kind. */
  const ownPlans = (text: string, how: { before?: string; live?: boolean } = {}): string | null => {
    const got = ownIn(text, owned.current.plans, how), found = got.own; let rest = got.rest; if (!found.length) return null;
    // "... and return in 4 weeks" is an instruction of its own. While somebody dictates, whatever else was said in the sentence stands in the text as well: it may be a finding
    const first = found[0], also = first.do === "list" ? "" : first.also;
    if (first.do !== "list" && also) { const more = `${also[0].toUpperCase()}${also.slice(1)}.`, i = instructions(also); if (how.live) rest = `${more} ${rest}`.trim(); else if (i.does.length && !i.rest) { rest = `${more} ${rest}`.trim(); first.also = ""; } }
    if (!now.current.w.enc.encounter_id) { drop(); setSheet(null); setAsked((a) => [...a, { id: ++ids.current, words: text.trim(), what: "free", lines: [ELSEWHERE], pressed: true }]); return rest; }
    drop(); setSheet(null); setLeft(null); const more = found.slice(1).flatMap((o) => (o.do === "list" ? [] : [`“${o.do === "save" ? "save this plan" : "my"}${o.do === "save" ? (o.name ? ` as ${o.name}` : "") : ` ${o.name} plan`}”`])); tell(""); owned.current.open(first, more.length ? `One plan at a time. Say or type ${more.join(" and ")} after this one.` : ""); return rest;
  };
  /** "Wrong chart", "move this note to Maria Garcia": the list of visits the dictated words can go to opens over them (useWrongChart.ts). */
  const wrong = (text: string): boolean => {
    const name = wrongChart(bare(text)), { w } = now.current; if (name === null) return false;
    statements.past(); drop(); setSheet(null); setLeft(null); tell(""); turn.current++;
    if (w.enc.encounter_id) w.whose.ask(name); else setAsked((a) => [...a, { id: ++ids.current, words: text.trim(), what: "free", lines: [ELSEWHERE], pressed: true }]);
    return true;
  };
  /** Instructions become lines to press; one that stands in the text already is not offered again. Returns those. */
  const prepare = (does: Doing[], typed: boolean): string[] => {
    const { w } = now.current, visit = w.enc.encounter_id, has = (s: string) => !w.note && !!w.transcript.trim() && stands(w.transcript.toLowerCase(), s.toLowerCase(), true), old = typed ? does.filter((d) => !d.next && has(d.say)) : [];
    const add = does.filter((d) => d.next || (typed ? !has(d.say) : d.eye === "ask")).map((d) => ({ ...d, id: ++ids.current, visit, typed, ...(d.next && { key: crypto.randomUUID(), files: `For the next visit: ${d.next}` }) }));
    if (add.length) setReady((all) => [...all, ...add.filter((d) => !all.some((x) => x.visit === visit && x.typed === typed && same(x.say, d.say)))]);
    return old.map((d) => d.say);
  };
  // A fact about the patient is told, not asked (facts.ts)
  const statements = useFacts(w, can && mode !== "off", { tell: (s) => tell(s), ready: (say, tip) => setReady((all) => {      // several told in a row that only add words are ONE line with one press
      const visit = now.current.w.enc?.encounter_id, here = all.filter((x) => x.visit === visit), why = tip ?? (ofAllergy(say) ? "The drug checks read no allergy in these words, and no list is changed." : ""), line = here.find((x) => x.fact && !x.busy);
      if (!visit || here.some((x) => same(x.say, say) || (x.fact && ` ${x.say}`.toLowerCase().includes(` ${say.toLowerCase()}`)))) return all;
      return line ? all.map((x) => (x === line ? { ...x, say: `${x.say}${/[.!?]$/.test(x.say) ? "" : "."} ${say}`, ...(why && !x.tip?.includes(why) && { tip: [x.tip, why].filter(Boolean).join(" ") }) } : x))
        : [...all, { say, eye: "none", id: ++ids.current, visit, typed: true, fact: true, ...(why && { tip: why }) }]; }),
    refuse: (say) => setAsked((a) => [...a, { id: ++ids.current, words: say, what: "free", lines: ["Not understood as one entry. Please add it at the list itself."], pressed: true }]) });
  const heardToday = useRef<() => SaidToday | null>(() => null);      // allergies and diseases said today and not on the lists (listen.py)
  const orders = (s: string) => !!instructions(bare(s)).does.length;
  const tells = (text: string) => factsIn(text, (s) => !!instructions(bare(s)).does.length || heard(s, false).asks.some((q) => q.what !== "free") || !!clinicAsk(bare(s)), (s) => !!cannot(s));
  /** Takes the facts of these words. A wording that may be a question ("Latex allergy") is looked up as well. */
  const place = (told: Fact[], live: boolean) => {
    if (now.current.w.enc.encounter_id) return statements.take(told, live);
    setAsked((a) => [...a, { id: ++ids.current, words: told.map((f) => f.say).join(" "), what: "free", lines: [ELSEWHERE], pressed: true }]);
  };
  // what the patient sees: a copy, so that the next question never puts the doctor's page in front of them
  const [facing, setFacing] = useState<Facing>(null), turned = useRef(0), faced = useRef(facing), open = useRef(sheet); faced.current = facing; open.current = sheet;
  const [shield, setShield] = useState(false), leftNow = useRef(left); leftNow.current = left;
  /** Turns a record to the patient, or says why not. Every way there goes through here. */
  const face = (s: Sheet): string | null => { const no = notFaced(s, now.current.w.enc); if (!no) setFacing({ ...s!, n: ++turned.current, upto: ids.current, left: leftNow.current }); return no; };
  // the second tap of a double tap must not press what lies under the button
  const unface = () => { setFacing(null); setShield(true); setTimeout(() => setShield(false), 600); };
  /** Whatever is still being looked for is not wanted any more: a late answer would open a record, or the patient's page, by itself. */
  const drop = () => { seq.current++; setAsked((a) => a.map((x) => (x.lines.at(-1) === LOOKING ? { ...x, lines: [...x.lines.slice(0, -1), "Not opened."] } : x))); };
  const voice = useRef<Voice | null>(null), muted = useRef(false), seq = useRef(0), ids = useRef(0), at = useRef(0), last = useRef<(Found & { id: number; back?: boolean; voice?: boolean; plain?: boolean }) | null>(null), sided = useRef<Ask["what"] | null>(null), sidedFace = useRef(false), told = useRef<{ id: number; q: Found } | null>(null), free = useRef(() => false), pressed = useRef(false);
  const now = useRef({ w, mode, can, takes }); now.current = { w, mode, can, takes };
  const aloud = () => now.current.can && now.current.mode === "aloud" && !muted.current;

  const change = (id: number, lines: string[]) => setAsked((a) => a.map((x) => (x.id === id ? { ...x, lines } : x)));
  const speak = (say: Clip[], fresh: boolean) => {
    if (!fresh || !aloud()) return;
    if (faced.current && say.some((c) => c === "on_screen" || c === "look")) return;      // the screen belongs to the patient now
    if (!pressed.current) { if (free.current()) voice.current?.say(say); return; }
    // the very first press also loads the voice: the answer stands on the screen meanwhile, and is said if that takes seconds only and nothing else was asked or begun
    const mine = seq.current, at = Date.now(); void voice.current?.loaded.then(() => { if (seq.current === mine && pressed.current && aloud() && Date.now() - at < 5000) voice.current?.say(say); });
  };
  // One question: its lines at once; a scan is looked up first, and "on the screen" is said only when it is there.
  const reply = (q: Found, fresh: boolean, id: number, before: string, again = false): string[] => {
    const { w } = now.current;
    if (q.what === "close") { voice.current?.hush(); setSheet(null); setFacing(null); return ["Closed."]; }
    if (q.what === "patient") { const s = open.current, eye = q.eye === "OD" || q.eye === "OS" ? q.eye : null; return [face(s && eye ? { ...s, eye, ...(s.scans && { scans: s.scans.filter((x) => x.eye === eye) }) } : s) ?? "Shown to the patient."]; }
    if (!w.enc.encounter_id && HERE.includes(q.what)) { drop(); setSheet(null); return ["That belongs to an open visit. Please ask it there."]; }
    if (q.what === "remind") {      // an open record, or one that is still being looked for, stays
      const keep = reminder(q.ask ?? q.words); speak(["look"], fresh); if (!keep) return ["Not kept as a reminder."];
      if (!again) kept.add(keep.text);
      else if (!kept.now().reminders.some((r) => same(r.text, keep.text))) return [`You asked for this reminder: “${keep.text}”. It was put away.`];
      if (kept.now().closed) return [notKept(keep.text)];
      return [`Reminder: “${keep.text}”.${keep.timed ? " It does not ring at a time or come back on another day: for that, say “Remind me next visit to ...” or put it into the plan." : ""} It stands below the dictation and in the signing window until you press Done, also after you have left this visit, for a day at most. It is not part of the note.`];
    }
    if (q.what === "free") {      // any other question: the entries of this record that hold its words
      const mine = seq.current, asked = bare(q.words), clinic = q.ask || ownOnly.current ? null : clinicAsk(asked);
      if (clinic) {      // about the doctor's day, not about this patient: from the clinic's lists. Only the count is said here, the names stand behind a press (Clinic.tsx)
        if (!w.enc.encounter_id) { drop(); setSheet(null); return ["That is a question about the clinic. Please ask it by itself."]; }
        const byHand = typing.current && untouched(); setSheet({ show: "clinic", eye: null, asked, n: id });
        lookAtClinic(clinic, w.enc.encounter_id).then((c) => {
          if (seq.current !== mine) return; setSheet({ show: "clinic", eye: null, asked, n: id, clinic: c }); change(id, [c.line]); speak([c.kind === "none" ? "look" : "on_screen"], fresh);
          const to = byHand && byHand() && goesBy(clinic, c); if (to) leaveTo(to);
        }).catch((x) => { if (seq.current === mine) { setSheet({ show: "clinic", eye: null, asked, n: id, err: errText(x) }); change(id, ["Could not be looked up."]); speak(["look"], fresh); } });
        return [LOOKING];
      }
      setSheet({ show: "found", eye: null, asked }); const then = aboutNext(q.words); if (then || /\b(?:remind me|reminder)\b/i.test(q.words)) setNote((n) => [n, then ? "This was looked up, nothing was kept. To keep something for the next visit say “Remind me next visit to ...”." : "This was looked up, nothing was kept. For a reminder say “Remind me to ...”."].filter(Boolean).join(" "));
      lookUp(w.enc, q.ask ?? asked, { transcript: `${w.transcript} ${before}`.trim(), told: w.note?.told ?? [] }).then((look) => {
        if (seq.current !== mine) return;
        const { w } = now.current, short = unsure(w.enc) ? null : look.short, own = short?.today ? todaysLine(w.enc, w.note?.findings ?? null, short.today, short.eye) : "", lines = short ? (short.first ? [own, ...short.lines] : [...short.lines, own]).filter(Boolean) : [];
        look = { ...look, short: short && lines.length ? { ...short, lines } : null };      // the numbers of today are in no signed note: the page adds them, and says so
        const say = look.short?.say && !look.short.first ? shortClips(look.short.say, w.enc.date_of_service) : null;
        // words that no signed entry holds may stand in today's: that comes first, or "No entry holds ..." reads as if nobody had said it
        const here = look.missing.length && w.enc.encounter_id ? todayHolds(look.missing, { note: w.note, transcript: w.transcript }) : []; if (here.length) setAsked((a) => a.map((x) => (x.id === id && !x.today ? { ...x, today: here } : x)));
        if (look.beside && !look.since && w.note) setAsked((a) => a.map((x) => (x.id === id && x.today ? { ...x, today: undefined } : x)));      // today's words stand beside the earlier ones
        const any = look.short || Object.keys(look.beside?.fields ?? {}).length || look.story || look.who || look.since || look.worked || look.may || look.kind?.rows.length || look.chart.length || look.visits.length;
        // today's orders, prescriptions or follow-up were asked for and stand above: an empty search is one quiet line below them, no page of its own
        const of = w.enc.encounter_id && w.note ? ofNote(asked)?.kind : null; if (!any && !look.searched.unsigned.length && (of === "orders" || of === "medications" || of === "follow_up")) { setSheet(null); change(id, ["Nothing else on file with these words."]); return; }
        setSheet({ show: "found", eye: null, asked, look }); change(id, look.short ? lines : [foundLine(look, w)]); speak(say && known(say) ? say : any ? ["on_screen"] : ["look"], fresh);
      }).catch((x) => { if (seq.current === mine) { setSheet({ show: "found", eye: null, asked, err: errText(x) }); change(id, ["Could not be looked up."]); speak(["look"], fresh); } });
      return [LOOKING];
    }
    const a = answer(q, w.enc, { ...heardSoFar(`${w.transcript} ${before}`, w.note), today: heardToday.current(), more: !!before && heardSoFar(before).allergy }, dateWords);
    if (a.show && ["oct", "photo", "field", "report"].includes(a.show)) {
      const show = a.show, eye = a.eye ?? null, mine = seq.current, doubt = a.say.length > 0;
      setSheet({ show, eye });
      getImaging(w.enc.patient_id).then((d) => {
        if (seq.current !== mine) return;                     // another question came meanwhile
        const scans = d.patient?.patient_id === w.enc.patient_id ? scansFor(d.studies ?? [], show, eye) : [];
        if (!scans.length) { setSheet(null); change(id, ["Nothing on file."]); speak(doubt ? ["look"] : ["none"], fresh); return; }
        setSheet({ show, eye, scans }); const no = q.patient && face({ show, eye, scans }); change(id, [...a.lines, ...scans.map(titleOf), ...(no ? [no] : [])]); speak(doubt ? ["look"] : ["on_screen"], fresh);
      }).catch((x) => { if (seq.current === mine) { setSheet({ show, eye, err: errText(x) }); change(id, ["Could not be loaded."]); speak(["look"], fresh); } });
      return [...a.lines, LOOKING];
    }
    if (a.show === "pressures" || a.show === "visions") {
      const show = a.show, eye = a.eye ?? null, mine = seq.current, doubt = a.say.length > 0;
      setSheet({ show, eye });
      overTime(w.enc).then((over) => {
        if (seq.current !== mine) return;
        const n = Math.max(...(eye ? [eye] : (["OD", "OS"] as const)).map((e) => over[e].visits.filter((v) => (show === "pressures" ? v.iop : v.va_cc || v.va_sc)).length));
        setSheet({ show, eye, over }); const no = q.patient && (n ? face({ show, eye, over }) : null); const { w } = now.current, of: Measure = show === "pressures" ? "iop" : "va", last = doubt || unsure(w.enc) ? null : lately(over, eye ? [eye] : ["OD", "OS"], of), say = !q.patient && last?.say && shortClips(last.say, w.enc.date_of_service);
        change(id, [...a.lines, ...(last ? [last.line, todaysLine(w.enc, w.note?.findings ?? null, of, eye)].filter(Boolean) : [n ? `On the screen: measured at ${n} signed visit${n === 1 ? "" : "s"}.` : "Nothing was measured at a signed visit."]), ...(no ? [no] : [])]); speak(doubt || !n ? ["look"] : say && known(say) ? say : ["on_screen"], fresh);
      }).catch((x) => { if (seq.current === mine) { setSheet({ show, eye, err: errText(x) }); change(id, ["Could not be loaded."]); speak(["look"], fresh); } });
      return [...a.lines, LOOKING];
    }
    setSheet(a.show ? { show: a.show, eye: a.eye ?? null } : null);
    speak(a.say, fresh);
    return a.lines;
  };
  /** `began`: when the passage began to be said. What comes soon behind a question is told by that, never by when it was understood: a slow machine takes seconds for it.
   *  `waits`: nobody has said anything since. Who asks waits for the answer; who goes on was dictating, and then every word stays in the text. */
  const take = useCallback((text: string, waits: boolean, fresh: boolean, began: number): string => {
    const { can, mode, w } = now.current;
    if (!can || mode === "off" || !w.enc) return text;
    pressed.current = false;
    if (waits && answered(text, "said", began)) return "";
    if (waits && bare(text) !== text.trim() && wrong(text)) return "";      // "Chart, wrong patient." Without "chart" it stays in the text, and the page asks (useWrongChart.ts)
    const said1 = asksIn(text).length ? "" : answer1.current.passed(began); if (said1) return `${said1} ${text}`;      // "Right eye." "Lids clear.": it was dictated, not an answer
    const others = ownPlans(text, { before: w.transcript }); if (others !== null) { if (!others) return ""; text = others; }
    const l = last.current, soon = !!l && began - at.current < 8000, before = told.current; told.current = null;
    let lead = "", qs = asksIn(text); if (!qs.length && soon && !l!.back && (sided.current || l!.what === "free")) { const o = other(text); if (o) qs = [o]; } const same = before ? qs.find((q) => q.what === before.q.what && q.eye === before.q.eye) : undefined;       // answered already, while the passage was being heard again
    if (before && !same) setAsked((a) => a.map((x) => (x.id === before.id ? { ...x, lines: [...x.lines, "Heard again, the words were different."], back: true } : x)));
    let kept: Left = null;
    if (qs.length && (hangs(w.transcript, text, qs[0]) || (!waits && !same))) { const q = qs.at(-1)!; kept = { words: q.words, why: waits ? "part" : "went on", q }; qs = []; }
    // "Chart, last pressure right eye." and then "18 today.": it was the label of that value, and a value without its label could be taken for another one
    // "When was her last injection?" "About a month ago.": asked of somebody in the room, so both stand in the text, side by side. Only what was asked in the dictation, and only while nothing else was dictated since
    const behind = without(text, qs).trim();
    if (soon && l?.plain && !l.back && replied(behind)) { l.back = true; setAsked((a) => a.map((x) => (x.id === l.id ? { ...x, back: true } : x))); lead = `${l.words} `; if (!qs.length) kept = { words: l.words, why: "answered", q: l }; }
    if (l && behind) l.plain = false;
    if (!lead && soon && l && !l.back && valueFirst(text, l.what !== "free" ? l.what : /\b(?:pressures?|iop)\b/i.test(l.words) ? "pressure" : /\bvision\b/i.test(l.words) ? "vision" : l.what, w.transcript, l.eye)) { l.back = true; setAsked((a) => a.map((x) => (x.id === l.id ? { ...x, back: true } : x))); kept = { words: l.words, why: "value" }; text = `${l.words.replace(/[.?!,\s]*$/, ".")} ${text}`; qs = []; }
    const eye = soon && l && (!l.eye || /^\s*and\b/i.test(text)) && !["visit", "exam", "medicines", "allergies", "missing", "treatments", "remind"].includes(l.what) ? eyeAlone(text) : null, orders = spokenTo(without(text, qs), w.transcript), rest = orders.text, over = [...allPassed(text), ...plainPassed(text)].sort((x, y) => x.start - y.start), open = over.at(-1) ?? null, unheard = unclear(rest), aside = unheard && reminder(unheard) ? findingIn(unheard) : -1, unknown = aside > 0 ? unheard!.slice(0, aside).replace(/[\s,;:\u2013\u2014-]+$/, "") : unheard;      // `rest`: a question that is answered is not also "not answered"; `text`: one in front of it was passed over
    const more = !kept && !qs.length && soon && l?.voice && l.what !== "remind" ? joined(l.words, text) : null;      // a long breath in the middle of a question by press
    const main: Left = kept ?? (more ? { words: text, why: "eye", q: more } : eye ? { words: eye, why: "eye", ...(/^and\b/i.test(eye) && { q: { what: "same" as const, eye: /right/i.test(eye) ? "OD" as const : /left/i.test(eye) ? "OS" as const : "OU" as const, words: eye, start: 0, end: 0 } }) } : unknown ? { words: unknown, why: "unknown", q: { what: reminder(unknown) ? "remind" : "free", eye: null, words: unknown, start: 0, end: 0 } } : open ? { words: open.words, why: "went on", q: open } : null);
    const also = over.map((q) => q.words).filter((x) => x !== main?.words); setLeft(main && also.length ? { ...main, also } : main);
    prepare(orders.does, false);
    const asks = qs.filter((q) => q !== same);
    if (asks.length > 1) speak(["look"], fresh);              // two answers in one breath could be taken for each other
    const rows = asks.map((q) => row(q, fresh && asks.length === 1, rest));
    add(rows); if (last.current && rows.some((x) => x.id === last.current!.id) && plainly(last.current.words)) last.current.plain = true;
    return lead + rest;
  }, []);
  /** Two questions in one breath: only the last one opened a record. */
  const add = (rows: Asked[]) => { if (rows.length) setAsked((a) => [...a, ...rows.map((x, i) => (rows.slice(i + 1).some((y) => y.what !== "remind") && x.lines.at(-1) === LOOKING ? { ...x, lines: [...x.lines.slice(0, -1), "Not opened: another question came."] } : x))]); };
  /** The doctor says that it was a question (or an eye that belonged to one): out of the text it goes, if it still stands there once. */
  const answerLeft = () => {
    if (!left) return;
    pressed.current = false;
    // an eye only while it is the last thing in the text: with a finding behind it, or after somebody edited the text, it may be another heading
    const t = w.transcript, at = t.lastIndexOf(left.words), clean = at >= 0 && (left.q ? t.indexOf(left.words) === at : !t.slice(at + left.words.length).trim());
    if (clean) w.setText((t.slice(0, at).trimEnd() + " " + t.slice(at + left.words.length).trimStart()).trim());
    setLeft(clean || at < 0 ? null : { words: left.words, why: "hand" });
    if (left.q) { const x = row(left.q, false, w.transcript); setAsked((a) => [...a, { ...x, back: !clean || x.back }]); }
  };
  const row = (q: Found, fresh: boolean, before: string): Asked => {
    if (q.what !== "remind") answer1.current.drop();      // something else was asked: the next words are no answer to the note's question any more
    const id = ++ids.current, was = last.current; if (q.what !== "remind") seq.current++;
    if (q.what !== "remind") setAsked((a) => a.map((x) => (x.lines.at(-1) === LOOKING ? { ...x, lines: [...x.lines.slice(0, -1), "Not opened: another question came."] } : x)));
    // the newest question counts: "Is there an APD in the right eye?", "And the left eye?"
    const again = q.what === "same" && was?.what === "free" && (q.eye === "OD" || q.eye === "OS") ? otherEye(was.words, q.eye) : null;
    if (again) q = { ...(heard(again, false).asks[0] ?? q), what: "free", eye: null, words: again };      // read anew: "Did the injection in the left eye help?" is sent in the words the server knows
    if (q.what === "same" && !sided.current) return { id, words: q.words, what: q.what, lines: ["Nothing was asked before that has an eye."] };
    if (q.what === "same") { const what = sided.current!; q = { ...q, what, ...(faced.current && sidedFace.current && { patient: true as const }), words: `${q.words.replace(/[.?!]*$/, "")} (${SIDED[what]})?` }; }
    if (SIDED[q.what]) { sided.current = q.what; sidedFace.current = !!q.patient; }
    if (q.what === "repeat" && !was) return { id, words: q.words, what: q.what, lines: ["Nothing was asked before."] };
    if (q.what !== "repeat" && q.what !== "close") { last.current = { ...q, id }; at.current = Date.now(); }
    const ask: Found = q.what === "repeat" ? { ...q, what: was!.what, eye: was!.eye, ...(faced.current && was!.patient && { patient: true as const }), ...((was!.what === "free" || was!.what === "remind") && { words: was!.words, ask: was!.ask }), ...(was!.quiet && { quiet: true as const }) } : { ...q };
    // about today's note: its own words first, below them what the record says of earlier visits. Aloud only "on the screen": the patient hears it
    const { w } = now.current, r = w.readiness, t: Today = { note: w.note, transcript: w.transcript, open: r.blockers, headline: r.headline, ready: r.ready, next: (w.enc.context?.next_time as NextTime[] | undefined)?.filter((x) => !x.ended_on).map((x) => ({ words: x.words, now: x.place === "now" })) };
    let kind = w.enc.encounter_id && !ownOnly.current && !q.patient ? ofNote(ask.words) : null; const forgot = ask.what === "missing" || kind?.kind === "open";
    if (forgot && w.enc.encounter_id) { if (w.note) kind = { kind: "open" }; else { kind = null; ask.what = "missing"; } }      // "what is missing": before there is a note the headings that were not heard, then what holds the signature
    const mine = kind && fromNote(kind, t);
    if (mine) speak(["on_screen"], fresh);
    if (mine?.only) { drop(); setSheet(null); return { id, words: q.words, what: "today", lines: [...mine.lines, ...(forgot ? answer({ what: "missing", eye: null }, w.enc, heardSoFar(`${w.transcript} ${before}`, w.note), dateWords).lines.filter((l) => l.startsWith("Not heard yet")) : [])] }; }
    const meds = mine || !w.enc.encounter_id ? [] : saidOf(now.current.takes, ask);
    return { id, words: q.words, what: ask.what, ...((mine || meds.length > 0) && { today: mine?.lines ?? meds }), lines: reply(ask, fresh && !mine, id, before, q.what === "repeat") };
  };
  /** Public demo: a question that is pressed, for visitors without a microphone. While somebody dictates it is answered like a spoken one: aloud only when nobody speaks. */
  const press = (words: string, live: boolean) => {
    const q = questions(words)[0] ?? freely(words); if (!DEMO || !q || !now.current.can || mode === "off") return;
    assist.begin();
    pressed.current = !live; const x = row(q, true, now.current.w.transcript); setAsked((a) => [...a, { ...x, pressed: true }]);
  };
  /** Something the assistant does not do is said in one line, not looked up in the record. */
  const refused = (t: string): boolean => {
    const no = questions(`Chart, ${bare(t)}`).length ? null : cannot(bare(t)); if (!no) return false;
    drop(); setSheet(null); setAsked((a) => [...a, { id: ++ids.current, words: t, what: "free", lines: [!now.current.w.enc?.encounter_id && no.includes("ready to add") ? ELSEWHERE : no], pressed: true }]); return true;
  };
  /** Typed into the box: a wording that is known is answered at once, everything else is looked up. The doctor sits at the screen, so nothing is said aloud. */
  const typing = useRef(false), ownOnly = useRef(false);      // while a typed question is answered; "Search this patient's record instead"
  // again: the button "Try again" looks the answer up, it goes nowhere
  const type = (words: string, own = false, again = false) => {
    let beside = "";
    if (!own && !again && answered(words, "typed")) return;
    // "Sorry, he has no asthma.", "That was wrong.": about what was told, not about the note
    if (!own && !again && now.current.can && now.current.mode !== "off") { const off = statements.takeOff(bare(words)); statements.past(); if (off === true) { turn.current++; drop(); setSheet(null); setLeft(null); return; } beside = off ?? ""; }
    const go = () => { typing.current = !again; ownOnly.current = own; try { typed(words); } finally { typing.current = ownOnly.current = false; } if (beside) tell(beside); };
    if (own || again || !fixed(words, go)) go();
  };
  /** Words that may correct the finished note ("Take out the timolol."): the server says whether they are one of the whole known corrections (backend/app/corrections.py). Then their row
   *  stands on the page, before and after, and waits for its press; else `go` does what was always done with them. False: nothing was asked, `go` is the caller's. */
  const turn = useRef(0), fixed = (words: string, go: () => void): boolean => {
    const { w, can } = now.current, t = bare(words), f = w.fixes; if (!can || !w.enc.encounter_id || !w.note) return false;
    if (/^(?:please )?(?:undo|revert)(?: (?:that|it|this|(?:the|my) last (?:change|correction)))?[\s.!]*$/i.test(t) && f.done) { if (!f.undo()) return false; drop(); setSheet(null); setNote(""); return true; }
    if (!mayFix(t) || clinicAsk(t) || instructions(t).does.some((d) => d.next)) return false;      // "Remind me next visit to cancel the OCT." is a note for that visit
    const mine = ++turn.current; setNote("");
    void f.ask(t).then((yes) => { if (mine !== turn.current) { tell(`Nothing was done with “${t}”: something else was asked meanwhile.`); return; } if (yes) { drop(); setSheet(null); setLeft(null); } else go(); });
    return true;
  };
  const typed = (words: string) => {
    let t = words.trim(); if (!t || !now.current.can) return;
    setLeft((l) => (l?.why === "hand" ? l : null)); if (!muted.current) setNote("");      // what was said about the question before does not belong under this one; its words are in the text
    if (wrong(t)) return;
    const others = ownPlans(bare(t)); if (others !== null) { if (!others) return; t = others; }
    const by = now.current.w.enc.encounter_id && instructions(bare(t)).does.length ? beside(bare(t), orders) : null; if (by) { place([by.told], false); t = by.rest; }      // it counts now, the instruction waits for its press
    const { does, rest, off, aside } = instructions(bare(t)); const undone = aside ? `Nothing was done with this: “${aside}”. Please tell it by itself.` : ""; if (off && !does.length) { tell([NOT_KEPT, undone].filter(Boolean).join(" ")); if (!rest) { drop(); setSheet(null); return; } }
    // on the chart or beside a phone call there is no note it could go into, and nobody must think that it was ordered
    if (does.length && !now.current.w.enc.encounter_id) { drop(); setSheet(null); setAsked((a) => [...a, { id: ++ids.current, words: does.map((d) => d.say).join(" "), what: "free", lines: [ELSEWHERE], pressed: true }]); if (!rest) return; }
    else if (does.length) {
      const old = prepare(does, true); if (aside) tell(undone); else if (old.length) tell(`This stands in your text already: ${old.map((s) => `“${s}”`).join(" ")}`);
      if (!rest) return;
    }
    const about = tells(rest || bare(t)), sure = about.told.some((f) => f.kind !== "maybe"); if (about.off) tell(TAKEN); else if (about.told.length) place(about.told, false);
    if (sure || about.off) { if (!about.rest) { drop(); setSheet(null); setLeft(null); return; } t = about.rest; }
    if (!does.length && !off && !sure && refused(t)) return;
    const t2 = (sure || about.off ? about.rest : rest) || t, { asks } = heard(t2, false), rows = (asks.length ? asks : [{ what: "free" as const, eye: null, words: t2, start: 0, end: 0 }]).map((q) => ({ ...row(q, false, now.current.w.transcript), pressed: true })); add(rows);
  };
  const tell = (s: string) => setNote(muted.current ? [s, SILENT].filter(Boolean).join(" ") : s);      // "the microphone hears the voice" stays for the visit
  /** Asked by press (press.ts). Gives back what belongs into the dictated text: sentences said behind the question. */
  const byVoice = (text: string, live: boolean, part: boolean): string => {
    if (!part && answered(text, "pressed")) { setSaid(text.trim()); return ""; }
    if (!part && now.current.can && now.current.mode !== "off" && wrong(text)) { setSaid(text.trim()); return ""; }
    if (!part && now.current.can && now.current.mode !== "off") { const out = taken(text, live); if (out !== null) return out; }
    // while dictating, a correction is written down like every other sentence, and its row comes from there (useCorrections.ts)
    if (!live && !part && now.current.mode !== "off" && !/[\ue000-\uf8ff]/.test(text) && fixed(text, () => { const rest = spokenAlone(text, live, part); if (rest) now.current.w.onCommit(rest); })) { setSaid(text); return ""; }
    return spokenAlone(text, live, part);
  };
  /** The same, asked by a press. While dictating a denial is a finding as well, so it stands in the text; an order about the list does not. */
  const taken = (text: string, live: boolean): string | null => {
    const off = !/[\ue000-\uf8ff]/.test(text) ? statements.takeOff(bare(text)) : null; statements.past(); if (off) setTimeout(() => { if (off !== true) tell(off); }); if (off !== true) return null;
    drop(); setSheet(null); setLeft(null); setSaid(text.trim()); const by = takesBack(bare(text)); return live && by && !by.last && !by.list ? text : "";
  };
  const spokenAlone = (text: string, live: boolean, part: boolean): string => {
    const on = now.current.can && now.current.mode !== "off";
    const others = on ? ownPlans(text, { live }) : null; if (others !== null) { setSaid(text.trim()); if (!others) return ""; text = others; }
    const by = on && now.current.w.enc.encounter_id && instructions(text).does.length ? beside(text, orders) : null; if (by) { place([by.told], live); if (!live) text = by.rest; }
    const { does, rest, off, aside } = on ? instructions(text) : { does: [], rest: text, off: undefined, aside: undefined };
    if (off && !aside && !does.length && !rest) { setLeft(null); setSaid(text); tell(NOT_KEPT); return ""; }
    const notes = on ? asDictated(text, live) : null; if (notes) { setLeft(null); prepare(notes, false); tell(`All of this is in your text.${notes.length ? "" : " Nothing is kept for the next visit."}`); return text; }
    if (live && does.length && /[\ue000-\uf8ff]/.test(text)) { setLeft(null); tell("Some of the words were not heard. All of it is in your text."); return text; }
    // a fact about the patient: while dictating it is written down like every other sentence, else it goes where it counts
    if (on && !does.length && !/[\ue000-\uf8ff]/.test(text)) {
      const { told, rest: more, said: says, off, plain } = tells(text), sure = told.some((f) => f.kind !== "maybe");
      if (told.length) place(told, live);
      if (sure || off) {
        const out = more ? questioned(more, live, part) : ""; if (!more) { setLeft(null); setSaid(text.trim()); drop(); setSheet(null); tell(""); }
        if (!live) { if (off) tell(TAKEN); return out; }
        tell(`This is in your text: “${says}”`); return !more || plain || out.trim() ? text : says;      // more than questions, or a question gave words back: then all of it stands, twice is seen and lost is not
      }
    }
    if (!does.length) return !live && !part && now.current.can && now.current.mode !== "off" && refused(text) ? "" : questioned(text, live, part);
    // an instruction: while dictating it is written down like every other sentence, else it waits for its press
    const says = does.map((d) => d.say).join(" "), old = prepare(does, !live), out = rest ? questioned(rest, live, part) : ""; if (!rest) { setLeft(null); setSaid(says); }
    if (live || old.length) tell(`This is in your text: “${live ? says : old.join(" ")}”`); else if (!rest) tell("");
    return live ? [out, says].filter(Boolean).join(" ") : out;
  };
  const questioned = (text: string, live: boolean, part: boolean): string => {
    const { asks, rest } = heard(text, live); if (!now.current.can) return rest; if (now.current.mode === "off") { setAsked((a) => [...a, ...asks.map((q) => ({ id: ++ids.current, words: q.words, what: q.what, lines: ["Not answered: the assistant was turned off."], voice: true }))]); return rest; } pressed.current = !live; told.current = null; setLeft(null);
    if (!asks.length) { tell(`No question was heard${/remind me|reminder/i.test(rest) ? ", and no reminder was kept" : ""}. Press Ask, ask, and wait a moment.`); return rest; }
    const said = rest.replace(/[\ue000-\uf8ff]/g, "…").replace(/\s+/g, " ").trim(), into = said ? `${asks.some((q) => q.what === "remind") ? "This is in your text:" : "Not part of the question, so it is in your text:"} “${said.length > 160 ? said.slice(0, 160) + "…" : said}”` : "";      // the page says it: words between a question and a finding are easily on the wrong side
    tell(into || (part ? "Some of the words were not heard. If the question is not right, correct it above and press Enter or the arrow." : "")); setSaid(asks.map((q) => q.words).join(" "));
    if (asks.length > 1) speak(["look"], true);
    const rows = asks.map((q) => ({ ...row(q, asks.length === 1, now.current.w.transcript), voice: true })); if (last.current) { last.current.voice = live; if (asks.length > 1) last.current.back = true; }      // a value behind two questions: whose label?
    add(rows);
    return rest;
  };
  /** The question is plain, but something else in its passage is not and is being heard again: the answer does not wait for that. */
  const early = (text: string) => { const qs = questions(text); if (qs.length !== 1 || !free.current() || hangs(now.current.w.transcript, text, qs[0])) return; pressed.current = false; const x = row(qs[0], true, without(text, qs)); told.current = { id: x.id, q: qs[0] }; setAsked((a) => [...a, x]); };
  const assist = useRef<Assist>({
    on: () => now.current.can && now.current.mode !== "off", take, early, awaits: (text) => answer1.current.awaits(text), heard: byVoice, sorry: tell, hushed: (words) => { const q = questions(words); if (q.length !== 1 || q[0].what !== "close" || without(words, q)) return false; drop(); setSheet(null); setFacing(null); return true; }, playing: () => voice.current?.playing ?? null, free,
    echoed: () => { muted.current = true; setNote(SILENT); },
    begin: () => { if (pressed.current) { pressed.current = false; voice.current?.hush(); }      // dictation starts: a pressed answer is not said into it, not even when its voice arrives late
      if (aloud()) (voice.current ??= new Voice()).open(() => setNote("The voice could not be loaded. Answers stay on the screen.")); }, hush: () => voice.current?.hush(),
  }).current;
  useEffect(() => () => voice.current?.close(), []);
  useEffect(() => { if (!can) { voice.current?.close(); voice.current = null; drop(); setSheet(null); } }, [can]);
  const setMode = (m: Mode) => { try { localStorage.setItem(key(), m); if (m !== "off") localStorage.setItem(key() + "sound", m); } catch { /* for this page only */ } setModeState(m); setNote(""); muted.current = false; now.current.mode = m; if (m === "aloud") assist.begin(); else { voice.current?.close(); voice.current = null; } if (m === "off") { drop(); setSheet(null); setFacing(null); setLeft(null); } };
  const { facts, dismiss, current, saidToday } = useListening(w, can && mode !== "off", kept, () => free.current() && !((voice.current?.playing?.until ?? 0) > Date.now()), () => speak(["look"], true));
  heardToday.current = saidToday;
  const close = () => { drop(); voice.current?.hush(); setSheet(null); };
  // Escape, wherever the cursor is: the voice stops and the record closes. A window on top of the page comes first.
  useEffect(() => { const k = (e: KeyboardEvent) => { if (e.key === "Escape" && !e.defaultPrevented && !dialogOpen()) shut.current(); }; addEventListener("keydown", k); return () => removeEventListener("keydown", k); }, []);
  const shut = useRef(close); shut.current = close;
  /** "That was no question": its words go back, to the end of the text, where they can be seen and moved. */
  const putBack = (id: number) => { const q = asked.find((x) => x.id === id); if (!q || q.back) return; if (last.current?.id === id) last.current.back = true; if (q.what === "remind") for (const r of kept.now().reminders) if (q.lines[0]?.includes(`“${r.text}”`)) kept.done(r.item); voice.current?.hush(); w.setText((w.transcript.trimEnd() + " " + q.words).trim()); setAsked((a) => a.map((x) => (x.id === id ? { ...x, back: true, ...(x.what === "remind" && { lines: ["Not kept as a reminder."] }) } : x))); if (q.what !== "remind") { drop(); setSheet(null); } };
  // Until it is pressed or put away it stands on the page, holds the signature and is asked about on the way out. A dictated one is over once its eye is there, its words are gone or the note is made
  const prepared = can && w.open ? ready.filter((d) => d.visit === w.enc?.encounter_id && (d.typed || d.next || (!w.made.includes(d.say) && stillAsks(w.transcript, d.say)))) : [], putAway = (id: number) => setReady((all) => all.filter((d) => d.id !== id));
  /** "Don't keep". After a press that got no answer it may be stored all the same, so it is taken back there too. */
  const away = async (id: number) => {
    const d = prepared.find((x) => x.id === id); if (!d?.next || !d.tried) return putAway(id); if (d.busy) return; patch(id, { busy: true });
    try { w.setNextTime(d.visit, (await pressNext(d.key!, "take back", d.visit)).next_time); putAway(id); tell(NOT_KEPT); } catch (x: any) { if (x?.status === 404) { putAway(id); tell(NOT_KEPT); } else { patch(id, { busy: false }); tell(`It may be kept for the next visit all the same: ${errText(x)}`); } }
  };
  const patch = (id: number, x: Partial<Prepared>) => setReady((all) => all.map((d) => (d.id === id ? { ...d, ...x } : d)));
  // the line says what its press files, worked out by the server (backend/app/told.py); until then, and when it is not sure, the words themselves stand there
  const asking = useRef(new Set<number>());
  useEffect(() => { for (const d of prepared) if (d.typed && !d.next && d.eye !== "ask" && !asking.current.has(d.id)) { asking.current.add(d.id); whatItFiles(d.visit, d.say, w.note).then(({ rows }) => { if (rows.length) patch(d.id, { files: rows.map((r) => r.label).join(". ") }); }).catch(() => {}); } });
  /** The press. With a note its rows go straight into it. Before one, or when the server is not sure, a typed one goes to the end of the dictated text and the eye of a dictated
   *  one into its own sentence. True: the text has a new sentence that is to be read like dictated words. */
  const accept = async (id: number, eye?: Side): Promise<boolean> => {
    const d = prepared.find((x) => x.id === id); if (!d || d.busy) return false;
    if (d.next) {      // on the patient, not in the note. The number stays the same when it is pressed again after a lost answer
      patch(id, { busy: true });
      try { const did = await keepNext(d.visit, d.key!, d.next); w.setNextTime(d.visit, did.next_time); if (now.current.w.enc?.encounter_id !== d.visit) return false;
        // The dictated sentence stays in the text. Only when nothing but it was said since the note was made is there nothing to add to the note
        const { transcript, made, note } = now.current.w, more = note && made && !changedSince(transcript, made) ? saidSince(transcript, made).trim() : "", out = !d.typed && !!more && more === d.say.trim() && plain(d.next); if (out) w.setText(made);
        putAway(id); tell(`Kept for the next visit: “${d.next}”.${d.typed || out || !note ? "" : " The sentence also stands in your dictated text."}`);
      } catch (x: any) { patch(id, { busy: false, tried: !x?.status || x.status >= 500 }); tell(`Not kept for the next visit: ${errText(x)}`); }
      return false;
    }
    const say = eye ? withEye(d.say, eye) : d.say, where = () => { const t = now.current.w.transcript.trimEnd(), at = d.typed ? -1 : t.lastIndexOf(d.say); return { t, at, behind: at < 0 ? "" : t.slice(at + d.say.length) }; };
    let did: Awaited<ReturnType<typeof w.tell>>; const had = !!w.note; patch(id, { busy: true });
    try { did = await w.tell(say, where().behind); } catch (x) { patch(id, { busy: false }); tell(`Not added: ${errText(x)}`); return false; }
    if (now.current.w.enc?.encounter_id !== d.visit) return false;
    const { t, at, behind } = where(); putAway(id);
    if (did !== "text") { if (at >= 0) w.setText((t.slice(0, at).trimEnd() + " " + behind.trimStart()).trim()); tell(did === "there" ? `This stands in the note already: “${say}”` : ""); return false; }
    if (!d.typed) { if (at >= 0) w.setText(t.slice(0, at) + say + behind); return false; }
    w.setText(!t ? say : /[.?!]$/.test(t) ? `${t} ${say}` : `${t}\n${say}`); return had;
  };
  // a prepared line that was not pressed, and a reminder the server does not have yet (no connection): only these would be lost
  const telling = useRef(""); telling.current = statements.waits; const undone = useRef(prepared); undone.current = prepared.filter((d) => d.typed || d.next);
  useEffect(() => askBeforeLeaving(() => { if (telling.current) return `Still being looked up: ${telling.current} Leave this visit all the same?`; if (undone.current.length) return `Not ${undone.current.every((d) => d.next) ? "kept for the next visit" : "added to the note"} yet: ${undone.current.map((d) => d.say).join(" ")} Leave this visit all the same?`; const r = kept.now().reminders.filter((x) => !x.saved).map((x) => x.text); return r.length ? `You asked to be reminded, and that is ${kept.now().closed || !now.current.w.open ? "not kept, because this visit is closed" : "not saved yet"}: ${r.join("; ")}. Leave this visit all the same?` : ""; }) as () => void, []);   // eslint-disable-line react-hooks/exhaustive-deps
  // turned on: as it was the last time here; the first time silent, because the patient would hear it (invented patients: aloud)
  const first = (): Mode => { try { return localStorage.getItem(key() + "sound") === "screen" ? "screen" : localStorage.getItem(key() + "sound") === "aloud" || DEMO ? "aloud" : "screen"; } catch { return "screen"; } };
  return { answers, can, mode, setMode, first, typed: !!w.transcript.trim(), asked, said, press, type, facing, shield, waiting: !!facing && ((!!left && left !== facing.left) || asked.some((x) => x.id > facing.upto && x.what !== "patient")), blank: !!facing && (!can || !!unsure(w.enc)), face: () => face(sheet), unface, draw: (m: Measure) => setSheet((s) => s && { ...s, show: m === "va" ? "visions" : "pressures" }), left: left?.why === "unknown" && w.fixes.rows.some((r) => !r.typed && left.words.includes(r.say.replace(/[.!\s]+$/, ""))) ? null : left, answerLeft, own, told: statements, prepared, fixing: w.fixes.rows.filter((r) => r.typed).length, accept, putAway: away, note, sheet, close, putBack, assist, facts, dismiss, current, reminders: kept.reminders, reminded: kept.done, closed: kept.closed, noted: w.note?.findings ?? null, reviewed: w.review, years: (w.enc?.context?.trend ?? []).length > 1, injected: (w.enc?.context?.treatments ?? []).some((t: Given) => !t.removed_at && (isInjection(t) || !t.code)), check: (eye: "OD" | "OS" | null) => answer({ what: "before", eye }, w.enc, heardSoFar(w.transcript, w.note), dateWords).lines, open: (show: "exam" | "treatments" | "before") => { seq.current++; setSheet({ show, eye: null }); } };
}
