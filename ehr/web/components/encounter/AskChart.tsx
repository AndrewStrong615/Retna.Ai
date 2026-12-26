"use client";
// The assistant's question box where no visit is open: on the patient's chart, beside a phone call that waits for an answer, on a signed visit. The same questions and
// the same answers as in the visit (lib/assistant/useAssistant.ts does the work), typed only: nothing is said aloud, nothing is written, there is no reminder here.
// The record is read again for every question, so no answer comes from a page that has stood there for an hour. The patient's name stands in every answer.
import { useEffect, useRef, useState } from "react";
import { errText, role } from "@/lib/api";
import { modeOf, useAssistant } from "@/lib/assistant/useAssistant";
import { askChart } from "@/lib/encounter/adapter";
import { ASSISTANT_ENABLED } from "@/lib/encounter/flag";
import type { useEncounter } from "@/lib/encounter/useEncounter";
import { dialogOpen } from "@/lib/keys";
import { born } from "@/lib/people";
import { dateWords } from "@/lib/time";
import { CLOSE, RecordSheet, Round, SEND, SPARK, Svg } from "./Assistant";
import "./encounter.css";

type Asked = { n: number; words: string; enc: any };
/** `busy`: something is typed or an answer is open, so nothing on the page may move away under it. */
export function AskChart({ patient, name, busy }: { patient: string; name: string; busy?: (b: boolean) => void }) {
  const [on, setOn] = useState(false);      // for whoever has turned the assistant on in a visit
  useEffect(() => { setOn(ASSISTANT_ENABLED && role() === "provider" && modeOf() !== "off"); }, []);
  return on ? <Box key={patient} patient={patient} name={name} busy={busy} /> : null;
}

function Box({ patient, name, busy }: { patient: string; name: string; busy?: (b: boolean) => void }) {
  const [q, setQ] = useState(""), [asked, setAsked] = useState<Asked | null>(null), [open, setOpen] = useState(false), [waits, setWaits] = useState(false), [err, setErr] = useState("");
  const n = useRef(0), root = useRef<HTMLDivElement>(null), box = useRef<HTMLInputElement>(null), tell = useRef(busy); tell.current = busy;
  const ask = async (words: string) => {
    const t = words.trim(), mine = ++n.current; if (!t) return;
    setWaits(true); setErr(""); setOpen(false);      // the answer before does not stand under a new question
    try { const enc = await askChart(patient); if (n.current === mine) { setAsked({ n: mine, words: t, enc }); setOpen(true); setQ((old) => (old.trim() === t ? "" : old)); } }
    catch (x) { if (n.current === mine) setErr(errText(x)); }
    if (n.current === mine) setWaits(false);
  };
  const close = (back = false) => { n.current++; setOpen(false); setWaits(false); setErr(""); if (back) box.current?.focus(); };
  const holds = !!q.trim() || open || waits;
  useEffect(() => { tell.current?.(holds); return () => tell.current?.(false); }, [holds]);
  useEffect(() => { if (!document.activeElement || document.activeElement === document.body) root.current?.focus({ preventScroll: true }); }, [open, waits]);      // the button that was pressed is gone: the keyboard goes on from here
  const shut = useRef(close); shut.current = close; const there = open || waits || !!err;
  useEffect(() => { if (!there) return; const k = (e: KeyboardEvent) => { if (e.key === "Escape" && !e.defaultPrevented && !dialogOpen()) shut.current(); }; addEventListener("keydown", k); return () => removeEventListener("keydown", k); }, [there]);
  return (
    <div ref={root} tabIndex={-1} className="ws askchart" data-testid="ask-chart" data-patient={patient}>
      <form className="askbox" onSubmit={(e) => { e.preventDefault(); void ask(q); }}><Svg d={SPARK} />
        <input ref={box} value={q} onChange={(e) => setQ(e.target.value)} maxLength={300} autoComplete="off" aria-label={`Ask about ${name}`} placeholder={`Ask about ${name}`} data-testid="ask-chart-box" />
        {q.trim() && <button className="primary round" aria-label="Ask" title="Ask" data-testid="ask-chart-go"><Svg d={SEND} /></button>}</form>
      {waits && <p className="muted small" role="status">Looking for it…</p>}
      {err && <p className="bad small" role="alert" data-testid="ask-chart-error">Not answered: {err} Your question still stands in the box.</p>}
      {asked && <Answer key="answer" x={asked} open={open} ask={(t) => void ask(t)} close={close} />}
    </div>);
}

/** Stays in the page while it is closed: "and the left eye?" belongs to the question before. */
function Answer({ x, open, ask, close }: { x: Asked; open: boolean; ask: (words: string) => void; close: (back?: boolean) => void }) {
  const { enc } = x, nobody = { open: true, provider: true, fromRecording: false, enc, note: null, transcript: "", setText: () => {} } as unknown as ReturnType<typeof useEncounter>;      // all that a question needs of a visit
  const a = useAssistant(nobody), last = a.asked.at(-1), done = useRef(0), now = useRef(0);
  useEffect(() => { if (done.current === x.n) return; done.current = x.n; a.type(x.words); }, [x.n]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (last && last.id !== now.current) { now.current = last.id; if (last.what === "close") close(); } }, [last?.id]);   // eslint-disable-line react-hooks/exhaustive-deps
  if (!open || !last || done.current !== x.n) return null;      // never the answer before under this question
  return <div className="askdrop" role="region" aria-label={`The assistant’s answer about ${enc.first_name} ${enc.last_name}`} data-testid="ask-chart-answer" data-answers={enc.patient_id}>
    {!a.sheet && <Round d={CLOSE} name="Close" onClick={() => close(true)} data-testid="ask-chart-close" />}
    {!a.sheet && <p className="small whose"><b>{enc.last_name}, {enc.first_name}</b> <span className="muted">{born(enc.dob)}</span></p>}
    <div aria-live="polite">{last.lines.map((l, i) => <p key={i} className={"ans" + (a.sheet && l.startsWith("On the screen") ? " sr" : "")} data-testid="ask-chart-line">{l}</p>)}<p className="q small">You asked: “{last.words}”</p></div>
    {a.note && <p className="small warn">{a.note}</p>}
    {a.sheet && <RecordSheet a={{ ...a, type: ask }} enc={enc} close={() => { a.close(); close(true); }} />}
    {enc.unsigned.length > 0 && a.sheet?.show !== "found" && <p className="muted small" data-testid="ask-chart-unsigned">Not signed yet, so not in this answer: the visit of {enc.unsigned.map(dateWords).join(", ")}.</p>}
  </div>;
}
