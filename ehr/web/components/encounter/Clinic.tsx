"use client";
// The answer to a question about the doctor's own day (lib/assistant/clinic.ts), and the box for such questions on Today. In a visit, on a chart and beside a call only the count
// stands there (`hide`): the patient in the chair can see the screen, so other patients' names need one more press, for every answer anew. Nothing here is ever read aloud, and the
// page for the patient (ForPatient.tsx) refuses it.
import { useEffect, useRef, useState } from "react";
import { errText, leaveTo, role } from "@/lib/api";
import { clinicAsk, type Clinic, type ClinicAsk, type Row } from "@/lib/assistant/clinic";
import { goesBy, lookAtClinic, untouched, modeOf } from "@/lib/assistant/useAssistant";
import { ASSISTANT_ENABLED } from "@/lib/encounter/flag";
import { clock } from "@/lib/time";
import { whenFree } from "@/lib/urgent";
import { TryAgain } from "../TryAgain";
import { CLOSE, Round, SEND, SPARK, Svg } from "./Assistant";
import "./encounter.css";

const FIRST = 12, GO: Record<string, string> = { "/schedule": "Open the schedule", "/tasks": "Open Tasks", "/worklist": "Open Today", "/patients": "Open the patient search" };
/** own: the same words, looked for in the record of the patient this stands beside. */
export function ClinicSheet({ c, err, hide = false, again, own, close }: { c?: Clinic; err?: string; hide?: boolean; again: () => void; own?: { id: string; name: string; ask: () => void }; close: () => void }) {
  const [names, setNames] = useState(!hide), [all, setAll] = useState(false), list = useRef<HTMLUListElement>(null), named = !!c?.rows.some((r) => r.name), open = names || !named, title = c?.other ? "The clinic" : "The clinic, today";
  const show = (f: () => void) => { f(); requestAnimationFrame(() => { if (document.activeElement === document.body) list.current?.focus({ preventScroll: true }); }); };      // the pressed button is gone. Whoever is typing the next question already keeps the cursor
  return (
    <section className="asheet clinic" role="region" aria-label={title} onKeyDown={(e) => { if (e.key.length === 1 && e.key !== " " && !e.ctrlKey && !e.metaKey && !e.altKey) e.preventDefault(); }} data-testid="clinic-sheet" data-kind={c?.kind}>
      <div className="head"><h2>{title} {c && <span className="muted small">as of {clock(new Date(c.at).toISOString())}</span>}</h2><Round d={CLOSE} name="Close" onClick={close} data-testid="clinic-close" /></div>
      <TryAgain what="The clinic’s lists could not be looked up:" err={err ?? ""} again={again} />
      {!c && !err && <p className="muted">Loading…</p>}
      {c && <>{c.notes.map((x) => <p key={x} className="muted small" data-testid="clinic-note">{x}</p>)}
        {own && c.kind === "all" && c.rows.some((r) => r.key === own.id) && <p className="muted small" data-testid="clinic-this">{own.name}, whose record this is, stands in this list, too.</p>}
        {named && !open && <p><button onClick={() => show(() => setNames(true))} data-testid="clinic-names">Show who ({c.rows.length})</button> <span className="muted small">Other patients’ names, on this screen.</span></p>}
        {open && c.rows.length > 0 && <ul ref={list} tabIndex={-1} data-testid="clinic-rows">{(all ? c.rows : c.rows.slice(0, FIRST)).map((r) => <Line key={r.key} r={r} />)}</ul>}
        {open && !all && c.rows.length > FIRST && <p><button className="mini" onClick={() => show(() => setAll(true))} data-testid="clinic-all">Show all {c.rows.length}</button></p>}
        <p className="acts">{c.go && <button className="primary" onClick={() => leaveTo(c.go!)} data-testid="clinic-go">{GO[c.go] ?? "Open the next patient"}</button>}
          {c.to && c.to[1] !== c.go && !(c.to[1] === "/worklist" && !own) && <button className="mini" onClick={() => leaveTo(c.to![1])} data-testid="clinic-to">{c.to[0]}</button>}
          {own && <button className="mini" onClick={own.ask} data-testid="clinic-own">Search {own.name}’s record instead</button>}</p></>}
    </section>);
}
const Line = ({ r }: { r: Row }) => <li><button className={r.urgent ? "urgent" : undefined} onClick={() => leaveTo(r.href)} data-testid="clinic-row" data-key={r.key}>
  {r.when && <span className="when">{r.when}</span>}<span>{r.name && <b>{r.name}</b>}{r.name && " "}{r.text}{r.tag && <span className="muted"> · {r.tag}</span>}</span></button></li>;

export type ClinicState = { n: number; words: string; ask: ClinicAsk; c?: Clinic; err?: string } | null;
/** One question at a time; an answer that comes after the next question was asked is thrown away. */
export function useClinic(here: string | null, page = false) {
  const [x, setX] = useState<ClinicState>(null), n = useRef(0);
  useEffect(() => () => { n.current++; }, []);
  const ask = (words: string, ask: ClinicAsk, retry = false) => {
    const mine = ++n.current, put = (more: Partial<NonNullable<ClinicState>>) => whenFree(() => { if (n.current === mine) setX({ n: mine, words, ask, ...more }); });
    setX({ n: mine, words, ask }); const still = retry ? () => false : untouched();      // "Try again" looks the answer up, it goes nowhere
    return lookAtClinic(ask, here, page).then((c) => { if (n.current !== mine) return; put({ c }); const to = still() && goesBy(ask, c); if (to) leaveTo(to); }).catch((e) => put({ err: errText(e) }));
  };
  return { x, ask, close: () => { n.current++; setX(null); } };
}
export function ClinicAnswer({ a, hide, own, close }: { a: ReturnType<typeof useClinic>; hide?: boolean; own?: { id: string; name: string; ask: () => void }; close: () => void }) {
  const { x } = a;
  return <><div className="sr" role="status" data-testid="clinic-said">{x ? x.c?.line ?? (x.err ? "" : "Looking for it…") : ""}</div>
    {x && <div className="askdrop" data-testid="clinic-answer">{x.c && <p className="ans" aria-hidden="true" data-testid="clinic-line">{x.c.line}</p>}<p className="q small">You asked: “{x.words}”</p>
      <ClinicSheet key={x.n} c={x.c} err={x.err} hide={hide} own={own} again={() => a.ask(x.words, x.ask, true)} close={close} /></div>}</>;
}

/** On Today: for whoever has turned the assistant on in a visit. It never takes the cursor: N opens the next patient. */
export function ClinicBox() {
  const [on, setOn] = useState(false), [q, setQ] = useState(""), a = useClinic(null, true), box = useRef<HTMLInputElement>(null);
  useEffect(() => { setOn(ASSISTANT_ENABLED && role() === "provider" && modeOf() !== "off"); }, []);
  if (!on) return null;
  const ask = (words: string) => { const t = words.trim(); if (!t) return; void a.ask(t, clinicAsk(t, true) ?? { kind: "none" }); setQ(""); };
  const close = () => { a.close(); if (!matchMedia("(pointer: coarse)").matches) box.current?.focus(); };
  return <div className="ws askchart" data-testid="clinic-box">
    <form className="askbox" onSubmit={(e) => { e.preventDefault(); ask(q); }}><Svg d={SPARK} />
      <input ref={box} value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => { if (e.key === "Escape" && a.x) { e.preventDefault(); close(); } }} maxLength={300} autoComplete="off" aria-label="Ask about your day or your patients" placeholder="Ask about your day or all your patients: who is waiting, who is above target…" data-testid="clinic-ask" />
      {q.trim() && <button className="primary round" aria-label="Ask" title="Ask" data-testid="clinic-ask-go"><Svg d={SEND} /></button>}</form>
    <ClinicAnswer a={a} close={close} />
    {a.x?.ask.kind === "none" && <p className="small muted">For a question about one patient, open the patient first and ask there.</p>}
  </div>;
}
