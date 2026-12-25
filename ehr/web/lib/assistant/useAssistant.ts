"use client";
// The assistant beside the doctor, step 1: a question said during the dictation is answered from this patient's chart, on the screen and, if chosen, aloud.
// It reads what the page has already, writes nothing and signs nothing. The dictation hands every finished passage to `take` before it is written down.
import { useCallback, useEffect, useRef, useState } from "react";
import { deviceTime, KINDS, when } from "@/components/Imaging";
import { errText } from "@/lib/api";
import { getImaging } from "@/lib/encounter/adapter";
import { ASSISTANT_ENABLED } from "@/lib/encounter/flag";
import type { useEncounter } from "@/lib/encounter/useEncounter";
import { dateWords } from "@/lib/time";
import { answer, heardSoFar, type Answer, type Clip } from "./answer";
import { joined, questions, unclear, without, type Ask, type Found } from "./ask";
import { scansFor, type Scan } from "./records";
import { Voice, type Playing } from "./voice";

export type Mode = "off" | "screen" | "aloud";
const KEY = "aetheris.assistant";
export type Asked = { id: number; words: string; what: Ask["what"]; lines: string[]; back?: boolean };
export type Sheet = { show: NonNullable<Answer["show"]>; eye: "OD" | "OS" | null; scans?: Scan[]; err?: string } | null;
/** What the dictation needs of it (lib/useDictation.ts). `free` is the dictation's answer to "may you speak now": is nobody else speaking? */
export type Assist = { on: () => boolean; take: (text: string, fresh: boolean) => string; early: (text: string) => void; playing: () => Playing | null; echoed: () => void; begin: () => void; hush: () => void; free: { current: () => boolean } };

const EYE: Record<string, string> = { OD: "right eye", OS: "left eye", OU: "both eyes", NA: "eye not recorded" };
export const takenOn = (s: Scan["s"]) => when(s.study_at) ?? deviceTime(s.study_local) ?? "date not recorded";
export const titleOf = (x: Scan) => `${KINDS[x.s.kind] ?? x.s.kind}, ${EYE[x.eye]}, ${takenOn(x.s)}`;

export function useAssistant(w: ReturnType<typeof useEncounter>) {
  const can = ASSISTANT_ENABLED && w.open && w.provider;
  const [mode, setModeState] = useState<Mode>("off");
  useEffect(() => { try { const m = localStorage.getItem(KEY); if (m === "screen" || m === "aloud") setModeState(m); } catch { /* no storage: off */ } }, []);
  const [asked, setAsked] = useState<Asked[]>([]), [lost, setLost] = useState(""), [sheet, setSheet] = useState<Sheet>(null), [note, setNote] = useState("");
  const voice = useRef<Voice | null>(null), muted = useRef(false), seq = useRef(0), at = useRef(0), last = useRef<Found | null>(null), told = useRef<{ id: number; q: Found } | null>(null), free = useRef(() => false);
  const now = useRef({ w, mode, can }); now.current = { w, mode, can };
  const aloud = () => now.current.can && now.current.mode === "aloud" && !muted.current;

  const change = (id: number, lines: string[]) => setAsked((a) => a.map((x) => (x.id === id ? { ...x, lines } : x)));
  const speak = (say: Clip[], fresh: boolean) => { if (fresh && aloud() && free.current()) voice.current?.say(say); };
  // One question: its lines at once; a scan is looked up first, and "on the screen" is said only when it is there.
  const reply = (q: Found, fresh: boolean, id: number, before: string): string[] => {
    const { w } = now.current;
    if (q.what === "close") { voice.current?.hush(); setSheet(null); return ["Closed."]; }
    const a = answer(q, w.enc, heardSoFar(`${w.transcript} ${before}`, w.note), dateWords);
    if (a.show && ["oct", "photo", "field", "report"].includes(a.show)) {
      const show = a.show, eye = a.eye ?? null, mine = seq.current, doubt = a.say.length > 0;
      setSheet({ show, eye });
      getImaging(w.enc.patient_id).then((d) => {
        if (seq.current !== mine) return;                     // another question came meanwhile
        const scans = d.patient?.patient_id === w.enc.patient_id ? scansFor(d.studies ?? [], show, eye) : [];
        if (!scans.length) { setSheet(null); change(id, ["Nothing on file."]); speak(doubt ? ["look"] : ["none"], fresh); return; }
        setSheet({ show, eye, scans }); change(id, [...a.lines, ...scans.map(titleOf)]); speak(doubt ? ["look"] : ["on_screen"], fresh);
      }).catch((x) => { if (seq.current === mine) { setSheet({ show, eye, err: errText(x) }); change(id, ["Could not be loaded."]); speak(["look"], fresh); } });
      return [...a.lines, "Looking for it…"];
    }
    setSheet(a.show ? { show: a.show, eye: a.eye ?? null } : null);
    speak(a.say, fresh);
    return a.lines;
  };
  const take = useCallback((text: string, fresh: boolean): string => {
    const { can, mode, w } = now.current;
    if (!can || mode === "off" || !w.enc) return text;
    // "Chart, last pressure." and, after a breath, "Right eye.": the eye belongs to the question, and must not stand in the text in front of the next finding
    const l = last.current, late = l && !l.eye && Date.now() - at.current < 8000 ? joined(l.words, text) : null;
    if (late) { text = late; setAsked((a) => a.filter((x) => x.words !== l!.words || x !== a.at(-1))); }
    setLost(unclear(text) ?? "");
    const qs = questions(text), before = told.current, rest = without(text, qs); told.current = null;
    const same = before ? qs.find((q) => q.what === before.q.what && q.eye === before.q.eye) : undefined;       // answered already, while the passage was being heard again
    if (before && !same) setAsked((a) => a.map((x) => (x.id === before.id ? { ...x, lines: [...x.lines, "Heard again, the words were different."], back: true } : x)));
    const open = qs.filter((q) => q !== same);
    if (open.length > 1) speak(["look"], fresh);              // two answers in one breath could be taken for each other
    const rows = open.map((q) => row(q, fresh && open.length === 1, rest));
    if (rows.length) setAsked((a) => [...a, ...rows]);
    return rest;
  }, []);
  const row = (q: Found, fresh: boolean, before: string): Asked => {
    const id = ++seq.current, was = last.current;
    if (q.what === "repeat" && !was) return { id, words: q.words, what: q.what, lines: ["Nothing was asked before."] };
    if (q.what !== "repeat" && q.what !== "close") { last.current = q; at.current = Date.now(); }
    const ask = q.what === "repeat" ? { ...q, what: was!.what, eye: was!.eye } : q;
    return { id, words: q.words, what: ask.what, lines: reply(ask, fresh, id, before) };
  };
  /** The question is plain, but something else in its passage is not and is being heard again: the answer does not wait for that. */
  const early = (text: string) => { const qs = questions(text); if (qs.length !== 1) return; const x = row(qs[0], true, without(text, qs)); told.current = { id: x.id, q: qs[0] }; setAsked((a) => [...a, x]); };
  const assist = useRef<Assist>({
    on: () => now.current.can && now.current.mode !== "off", take, early, playing: () => voice.current?.playing ?? null, free,
    echoed: () => { muted.current = true; setNote("The microphone hears the assistant's voice, so it is silent for the rest of this visit. An earbud solves that. Answers stay on the screen."); },
    begin: () => { if (aloud()) (voice.current ??= new Voice()).open(); }, hush: () => voice.current?.hush(),
  }).current;
  useEffect(() => () => voice.current?.close(), []);
  useEffect(() => { if (!can) { voice.current?.close(); voice.current = null; setSheet(null); } }, [can]);
  const setMode = (m: Mode) => { try { localStorage.setItem(KEY, m); } catch { /* for this page only */ } setModeState(m); setNote(""); muted.current = false; now.current.mode = m; if (m === "aloud") assist.begin(); else { voice.current?.close(); voice.current = null; } if (m === "off") { setSheet(null); setLost(""); } };
  /** "That was no question": its words go back, to the end of the text, where they can be seen and moved. */
  const putBack = (id: number) => { const q = asked.find((x) => x.id === id); if (!q || q.back) return; voice.current?.hush(); w.setText((w.transcript.trimEnd() + " " + q.words).trim()); setAsked((a) => a.map((x) => (x.id === id ? { ...x, back: true } : x))); setSheet(null); };
  return { can, mode, setMode, asked, lost, note, sheet, close: () => { seq.current++; voice.current?.hush(); setSheet(null); }, putBack, assist };
}
