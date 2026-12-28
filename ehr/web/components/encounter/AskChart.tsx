"use client";
// The assistant's question box where no visit is open: on the patient's chart, beside a phone call that waits for an answer, on a signed visit. The same questions and
// the same answers as in the visit (lib/assistant/useAssistant.ts does the work), typed only: nothing is said aloud, nothing is written, there is no reminder here.
// The record is read again for every question, so no answer comes from a page that has stood there for an hour. The patient's name stands in every answer.
import { useEffect, useRef, useState } from "react";
import { errText, role } from "@/lib/api";
import { forClinic, modeOf, useAssistant } from "@/lib/assistant/useAssistant";
import { askChart } from "@/lib/encounter/adapter";
import { ASSISTANT_ENABLED } from "@/lib/encounter/flag";
import type { useEncounter } from "@/lib/encounter/useEncounter";
import { dialogOpen } from "@/lib/keys";
import { born } from "@/lib/people";
import { dateWords } from "@/lib/time";
import { ClinicAnswer, useClinic } from "./Clinic";
import { CLOSE, RecordSheet, Round, SEND, SPARK, Svg } from "./Assistant";
import "./encounter.css";

type Asked = { n: number; words: string; enc: any; own: boolean };      // own: "search this record instead", also when the words are about the clinic
/** `busy`: something is typed or an answer is open, so nothing on the page may move away under it. */
export function AskChart({ patient, name, busy }: { patient: string; name: string; busy?: (b: boolean) => void }) {
  const [on, setOn] = useState(false);      // for whoever has turned the assistant on in a visit
  useEffect(() => { setOn(ASSISTANT_ENABLED && role() === "provider" && modeOf() !== "off"); }, []);
  return on ? <Box key={patient} patient={patient} name={name} busy={busy} /> : null;
}

function Box({ patient, name, busy }: { patient: string; name: string; busy?: (b: boolean) => void }) {
  const [q, setQ] = useState(""), [asked, setAsked] = useState<Asked | null>(null), [open, setOpen] = useState(false), [waits, setWaits] = useState(false), [err, setErr] = useState<{ words: string; why: string } | null>(null), [read, setRead] = useState("");
  const n = useRef(0), root = useRef<HTMLDivElement>(null), box = useRef<HTMLInputElement>(null), tell = useRef(busy); tell.current = busy;
  const clinic = useClinic(null);
  const ask = async (words: string, own = false) => {
    const t = words.trim(); if (!t) return; const mine = ++n.current, day = own ? null : forClinic(t);
    clinic.close(); if (day) { setWaits(false); setErr(null); setRead(""); setOpen(false); void clinic.ask(t, day); setQ((old) => (old.trim() === t ? "" : old)); return; }      // about the clinic: this patient's record is not opened for it
    setWaits(true); setErr(null); setRead(""); setOpen(false);      // the answer before does not stand under a new question
    try { const enc = await askChart(patient); if (n.current === mine) { setAsked({ n: mine, words: t, enc, own }); setOpen(true); setQ((old) => (old.trim() === t ? "" : old)); } }
    catch (x) { if (n.current === mine) { setErr({ words: t, why: errText(x) }); setQ((old) => (old.trim() ? old : t)); } }      // one that was pressed ("the left eye", a drug name) stands in the box now, to be asked again
    if (n.current === mine) setWaits(false);
  };
  const close = (back = false) => { n.current++; clinic.close(); setOpen(false); setWaits(false); setErr(null); setRead(""); if (back) box.current?.focus(); };
  const holds = !!q.trim() || open || waits || !!clinic.x;
  useEffect(() => { tell.current?.(holds); return () => tell.current?.(false); }, [holds]);
  // The button that was pressed is gone. With the cursor nowhere the next letter would be a shortcut of the page (K = the next patient), so it goes back into the box; not on a tablet, whose keyboard would cover the answer
  const used = useRef(false); if (open || waits || clinic.x) used.current = true;      // never when the page opens: J and K, and the call list, belong to the page until something is asked
  useEffect(() => { if (used.current && (!document.activeElement || document.activeElement === document.body)) (matchMedia("(pointer: coarse)").matches ? root : box).current?.focus({ preventScroll: true }); }, [open, waits, clinic.x?.n]);
  const shut = useRef(close); shut.current = close; const there = open || waits || !!err || !!clinic.x;
  useEffect(() => { if (!there) return; const k = (e: KeyboardEvent) => { if (e.key === "Escape" && !e.defaultPrevented && !dialogOpen()) shut.current(); }; addEventListener("keydown", k); return () => removeEventListener("keydown", k); }, [there]);
  return (
    <div ref={root} tabIndex={-1} className="ws askchart" data-testid="ask-chart" data-patient={patient}>
      <form className="askbox" onSubmit={(e) => { e.preventDefault(); void ask(q); }}><Svg d={SPARK} />
        <input ref={box} value={q} onChange={(e) => setQ(e.target.value)} maxLength={300} autoComplete="off" aria-label={`Ask about ${name}`} placeholder={`Ask about ${name}`} data-testid="ask-chart-box" />
        {q.trim() && <button className="primary round" aria-label="Ask" title="Ask" data-testid="ask-chart-go"><Svg d={SEND} /></button>}</form>
      {/* always in the page, or a screen reader would not say what comes into it */}
      <div className="sr" role="status" data-testid="ask-chart-said">{waits ? "Looking for it…" : read}</div>
      {waits && <p className="muted small" aria-hidden="true">Looking for it…</p>}
      {err && <p className="bad small" role="alert" data-testid="ask-chart-error">Not answered: “{err.words}”. {err.why}{q.trim() === err.words && " The question stands in the box."}</p>}
      <ClinicAnswer a={clinic} hide own={{ id: patient, name, ask: () => clinic.x && void ask(clinic.x.words, true) }} close={() => close(true)} />
      {asked && <Answer key="answer" x={asked} open={open} ask={(t) => void ask(t)} close={close} read={setRead} />}
    </div>);
}

/** Stays in the page while it is closed: "and the left eye?" belongs to the question before. */
function Answer({ x, open, ask, close, read }: { x: Asked; open: boolean; ask: (words: string) => void; close: (back?: boolean) => void; read: (text: string) => void }) {
  const { enc } = x, nobody = { open: true, provider: true, fromRecording: false, enc, note: null, transcript: "", setText: () => {}, onCommit: () => {}, fixes: { rows: [], done: null }, readiness: { blockers: [], headline: "", ready: false } } as unknown as ReturnType<typeof useEncounter>;      // all that a question needs of a visit
  const a = useAssistant(nobody), last = a.asked.at(-1), done = useRef(0), now = useRef(0), from = useRef(0);
  const mine = a.asked.filter((q) => q.id > from.current), lines = mine.at(-1)?.lines.join(" ") ?? "";      // "Any allergies? Last pressure right eye?": both
  useEffect(() => { if (done.current === x.n) return; done.current = x.n; from.current = last?.id ?? 0; a.type(x.words, x.own); }, [x.n]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (last && last.id !== now.current) { now.current = last.id; if (last.what === "close") close(); } }, [last?.id]);   // eslint-disable-line react-hooks/exhaustive-deps
  const fresh = done.current === x.n; useEffect(() => { if (open && fresh && lines) read(`${enc.first_name} ${enc.last_name}: ${mine.map((q) => q.lines.join(" ")).join(" ")}`); }, [open, fresh, lines]);   // eslint-disable-line react-hooks/exhaustive-deps
  if (!open || !last || !fresh) return null;      // never the answer before under this question
  return <div className="askdrop" role="region" aria-label={`The assistant’s answer about ${enc.first_name} ${enc.last_name}`} data-testid="ask-chart-answer" data-answers={enc.patient_id}>
    {!a.sheet && <Round d={CLOSE} name="Close" onClick={() => close(true)} data-testid="ask-chart-close" />}
    {!a.sheet && <p className="small whose"><b>{enc.last_name}, {enc.first_name}</b> <span className="muted">{born(enc.dob)}</span></p>}
    {mine.slice(0, -1).map((q) => <div key={q.id} data-testid="ask-chart-also">{q.lines.map((l, i) => <p key={i} className="ans">{l}</p>)}<p className="q small">You asked: “{q.words}”{q.lines.some((l) => l.startsWith("Not opened")) && <> <button className="mini" onClick={() => ask(q.words)}>Open it</button></>}</p></div>)}
    <div>{last.lines.map((l, i) => <p key={i} className={"ans" + (a.sheet && l.startsWith("On the screen") ? " sr" : "")} data-testid="ask-chart-line">{l}</p>)}<p className="q small">You asked: “{last.words}”</p></div>
    {a.note && <p className="small warn">{a.note}</p>}
    {enc.unsigned.length > 0 && <p className="small" data-testid="ask-chart-unsigned"><b>Not in this answer:</b> the visit of {enc.unsigned.map(dateWords).join(", ")}, which is not signed yet.</p>}
    {a.sheet && <RecordSheet a={{ ...a, type: ask }} enc={enc} close={() => { a.close(); close(true); }} />}
  </div>;
}
