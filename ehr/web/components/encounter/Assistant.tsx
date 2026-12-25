"use client";
// The assistant beside the doctor (lib/assistant): what was asked and answered, in the dictation card, and the record it opened.
// What was taken for a question is not in the dictated text, so every one stands here with its words and a way back.
import { EyeTag, ImageTile, KINDS, useLinks } from "@/components/Imaging";
import { TreatmentHistory } from "@/components/Treatments";
import { saidNone } from "@/components/ChartLists";
import { unsure } from "@/lib/assistant/answer";
import { chartOf } from "@/lib/speech/open";
import { takenOn, type Mode, type useAssistant } from "@/lib/assistant/useAssistant";
import type { Fact } from "@/lib/encounter/adapter";
import { AskByPress } from "@/components/Demo";
import { DEMO } from "@/lib/api";
import { todays } from "@/lib/encounter/overTime";
import { dateWords } from "@/lib/time";
import { Found } from "./Found";
import { OverTime } from "./OverTime";
import { LastExam } from "./Unchanged";
import { useEffect, useRef, useState } from "react";
import { dialogOpen, shortcutBlocked } from "@/lib/keys";
import type { useDictation } from "@/lib/useDictation";

export type Helper = ReturnType<typeof useAssistant>;
const EXAMPLES = ["catch me up (the whole record on one page, by eye)", "what changed since the last visit? since the laser? in 2025?", "summarize the last three visits", "everything about the right eye", "what is still open? is she due for anything?", "how old is she? who saw her last? who is her primary care doctor? does she need an interpreter?", "last pressure, right eye?", "last vision?", "highest pressure? target pressure?", "pressure history, right eye (all years, with the drops and treatments)", "vision history", "what was the pressure before the laser? was the pressure ever above 30? how far apart were the injections?", "can she take Diamox? is timolol OK for her? (allergies, diseases, and when she had it)", "which pressure drops are left?", "last injection, left eye?", "corneal thickness?", "allergies? medications?", "injection check, left eye", "show the last OCT, left eye", "show the last visual field, photo or report", "show the last visit, the last exam or the treatments", "what is still missing?", "repeat, close"];

const WHY = { unknown: ["Not answered:", "It stays in your text."], "went on": ["Not answered:", "You went on speaking, so it stays in your text. Ask, then wait a moment."],
  part: ["Not answered:", "It could be part of a sentence, so it stays in your text."], hand: ["Please take it out of the text by hand:", ""],
  value: ["Put back into your text:", "A value came right behind it."], eye: ["Said after your question:", "It stays in your text."] } as const;

const fileOf = (f: Fact) => `${f.file}${f.on ? ` (${dateWords(f.on)})` : ""}`;
/** One difference between what was said and the chart. It never says which of the two is right. */
export function FactLine({ f }: { f: Fact }) {
  return <><b>{f.about}{f.kind === "leaving" ? ":" : "."}</b> {f.said && <>Today: {f.said}. On file: </>}{fileOf(f)}</>;
}

type Mic = Pick<ReturnType<typeof useDictation>, "asking" | "question" | "unask">;
export function Assistant({ a, live, off, mic }: { a: Helper; live: boolean; off: boolean; mic: Mic }) {
  const [q, setQ] = useState(""), shown = useRef(""), now = useRef({ mic, on: false }); now.current = { mic, on: a.mode !== "off" && !off };
  // what was asked by voice stands in the box, where a misheard word can be corrected; what somebody is typing there stays
  useEffect(() => { const was = shown.current; if (a.said) { setQ((old) => (!old || old === was ? a.said : old)); shown.current = a.said; } }, [a.said]);
  // A = ask by voice; F9 = the same, also while the cursor is in a text box (a foot pedal set to it: at the slit lamp both hands are busy). Escape = never mind, and then it closes nothing
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") { if (!e.defaultPrevented && !dialogOpen() && now.current.mic.unask()) e.preventDefault(); } else if (((e.key.toLowerCase() === "a" && !shortcutBlocked(e)) || (e.key === "F9" && !shortcutBlocked(e, { allowTyping: true }))) && !e.shiftKey && now.current.on) { e.preventDefault(); now.current.mic.question(); } };
    addEventListener("keydown", k, true); return () => removeEventListener("keydown", k, true);
  }, []);
  const hears = mic.asking === "hearing";
  const last = a.asked.at(-1), before = a.asked.slice(0, -1).reverse();
  const back = (x: (typeof a.asked)[number]) => x.pressed ? null : x.back ? <span className="muted"> put {x.voice ? "" : "back "}at the end of the text</span> : <button className="mini" onClick={() => a.putBack(x.id)} disabled={off} data-testid="not-asked">Not a question: put the words {x.voice ? "into the text" : "back"}</button>;
  return (
    <div className="asst" data-testid="assistant" data-mode={a.mode}>
      <div className="top"><label htmlFor="asst">Assistant</label>
        <select id="asst" value={a.mode} onChange={(e) => { if (e.target.value === "off") mic.unask(); a.setMode(e.target.value as Mode); }} data-testid="assistant-mode"><option value="off">Off</option><option value="screen">Answers on the screen</option><option value="aloud">Answers aloud</option></select></div>
      {a.mode !== "off" && <>
        {!last && <p className="small muted">{live ? "Say" : "While you dictate, say"} “Chart, last pressure, right eye?”, or press Ask by voice and just ask.{a.mode === "aloud" && " The patient hears the answer."}</p>}
        <form className="askbox" onSubmit={(e) => { e.preventDefault(); if (q.trim()) { a.type(q); setQ(""); } }}>
          <input value={q} onChange={(e) => setQ(e.target.value)} onFocus={(e) => { if (q && q === shown.current) e.target.select(); }} maxLength={300} aria-label="Ask about this patient" title="Ask about this patient" placeholder="Why was timolol stopped?" data-testid="ask-box" /><button disabled={!q.trim()} data-testid="ask-go">Ask</button></form>
        <p className="byvoice"><button className={hears ? "rec" : ""} aria-pressed={hears} onClick={(e) => { if (e.detail < 2) mic.question(); }} disabled={off || mic.asking === "opening"} title="Key A. F9 works while you type, too: set a foot pedal to it." data-testid="ask-voice" data-asking={mic.asking}>{hears ? "Listening: ask now" : mic.asking === "opening" ? "Opening the microphone…" : mic.asking === "reading" ? "Reading your question…" : <>Ask by voice <kbd>A</kbd></>}</button>
          {hears && <button className="mini" onClick={mic.unask} data-testid="ask-never">Never mind</button>} <span className="small muted" role="status">{hears ? (live ? "This is not dictated. Pause, and the dictation goes on." : "Then pause.") : ""}</span></p>
        {DEMO && <AskByPress a={a} live={live} />}
        {last && <div aria-live={a.mode === "screen" ? "polite" : "off"}>{last.lines.map((l, i) => <p key={i} className="ans" data-testid="answer">{l}</p>)}<p className="q small">You asked: “{last.words}” {back(last)}</p></div>}
        {a.left && <p className="small warn" role="status" data-testid="not-understood">{WHY[a.left.why][0]} “{a.left.words}” {WHY[a.left.why][1]} {(a.left.q || a.left.why === "eye") && <button className="mini" onClick={a.answerLeft} disabled={off} data-testid="answer-left">{a.left.q ? a.left.why === "unknown" ? "Look it up, take it out of the text" : "Answer it, take it out of the text" : "It belonged to the question: take it out"}</button>}{a.left.also && <> Not answered either, and still in your text: {a.left.also.map((x) => `“${x}”`).join(", ")}.</>}</p>}
        {a.note && <p className="small warn" role="status" data-testid="assistant-note">{a.note}</p>}
        <button className="mini" onClick={() => a.type("catch me up")} data-testid="story-open-button">Catch me up</button> <button className="mini" onClick={() => a.type("what changed since the last visit")} data-testid="since-button">What changed?</button> <button className="mini" onClick={() => a.type("what is still open")} data-testid="still-open-button">Still open?</button>{" "}
        {a.years && <button className="mini" onClick={() => a.type("pressure history")} data-testid="over-open">Over the years</button>} {a.injected && <button className="mini" onClick={() => a.open("before")} data-testid="injection-check">Injection check</button>}
        {before.length > 0 && <details><summary>Asked before ({before.length})</summary><ul>{before.map((x) => <li key={x.id}>“{x.words}” {x.lines.join(" · ")} {back(x)}</li>)}</ul></details>}
        <details><summary>What it understands</summary><p>Any question about this patient, typed above, asked after a press on “Ask by voice” (A, or F9 while the cursor is in a text box: a foot pedal can be set to F9), or said in the dictation as “Chart, why was timolol stopped?”: it shows the entries of the record that hold those words. Answered aloud:</p><ul>{EXAMPLES.map((e) => <li key={e}>{e}</li>)}</ul><p className="muted">It reads this chart only. It writes nothing and sends nothing.</p></details></>}
    </div>);
}

export const LEAVING = "Before the patient leaves";
/** What was said and the chart says otherwise, and what is still open while the patient is here. It stands below the dictated text: above it, a new line pushed the text box away under the hand. */
export function Differs({ a, exam }: { a: Helper; exam?: string }) {
  if (a.mode === "off") return null;
  const seen = (f: Fact) => <button className="mini" onClick={(e) => { if (e.detail < 2) a.dismiss(f); }} data-testid="fact-seen">Seen</button>, differs = a.facts.filter((f) => f.kind !== "leaving"), open = a.facts.filter((f) => f.kind === "leaving"), live = a.mode === "screen" ? "polite" : "off";
  return <>{differs.length > 0 && <ul className="asst facts" aria-label="Differs from the chart" aria-live={live}>{differs.map((f) => <li key={f.id} data-testid="fact"><FactLine f={f} />
    <span className="acts">{exam && f.on === exam && /^(?:Right|Left) eye, (?!last)/.test(f.about) && <button className="mini" onClick={() => a.open("exam")}>Show that exam</button>}{/^(?:Last injection|Earlier treatment)$/.test(f.about) && <button className="mini" onClick={() => a.open("treatments")}>Show the treatments</button>}
      {seen(f)}</span></li>)}</ul>}
    {open.length > 0 && <section className="asst facts" aria-labelledby="leaving"><h3 id="leaving">{LEAVING}</h3><ul aria-live={live}>{open.map((f) => <li key={f.id} data-testid="leaving"><FactLine f={f} /><span className="acts">{seen(f)}</span></li>)}</ul></section>}</>;
}

const TITLE = { visit: "Last visit", exam: "Last exam", medicines: "Medications", treatments: "Treatments", oct: "OCT", photo: "Photos", field: "Visual fields", report: "Outside reports", before: "Before the injection", found: "Found in this record", pressures: "Over time", visions: "Over time" };
/** The record that was asked for: over the page and beside the dictation, or (`flow`, one column) under the dictation, never on top of it. The dictation goes on. "Chart, close" or the button closes it. */
export function RecordSheet({ a, enc, flow }: { a: Helper; enc: any; flow?: boolean }) {
  const s = a.sheet!, { urls, get } = useLinks(), c = enc.context ?? {}, last = c.previous?.[0], doubt = unsure(enc);
  return (
    <section className={flow ? "asheet flow" : "asheet"} role="region" aria-label={TITLE[s.show]} data-testid="record-sheet" data-show={s.show} ref={(el) => { if (flow && el && el.dataset.seen !== s.show) { el.dataset.seen = s.show; el.scrollIntoView({ block: "nearest" }); } }}>
      <div className="head"><h2>{TITLE[s.show]}{s.eye && ` · ${s.eye === "OD" ? "right eye" : "left eye"}`} <span className="muted small">{enc.last_name}, {enc.first_name} · {enc.dob}</span></h2><button onClick={a.close} data-testid="record-close">Close</button></div>
      {doubt && <p className="bad">{doubt}</p>}
      {s.err && <p className="bad" role="alert">{s.show === "found" ? "The question could not be looked up" : s.show === "pressures" || s.show === "visions" ? "The earlier visits could not be loaded" : "The scans could not be loaded"}: {s.err}</p>}
      {s.show === "found" && !s.err && <Found asked={s.asked!} look={s.look} ask={a.type} chart={chartOf(c)} now={(eye, of) => { const v = todays(enc.findings, a.noted, eye, enc.date_of_service, enc.encounter_id); return v && [of === "iop" && v.iop && `pressure ${v.iop}`, of === "va" && v.va_cc && `vision with correction ${v.va_cc}`, of === "va" && v.va_sc && `vision without correction ${v.va_sc}`].filter(Boolean).join(", "); }} />}
      {(s.show === "pressures" || s.show === "visions") && !s.err && (s.over ? <OverTime key={s.show} over={s.over} eye={s.eye} first={s.show === "visions" ? "va" : "iop"} enc={enc} noted={a.noted} /> : <p className="muted">Loading…</p>)}
      {s.show === "visit" && last && <><p><b>{dateWords(last.date_of_service)}</b>{last.provider && ` · ${last.provider}`}</p><p><b>Assessment</b> {last.assessment_text || "none on file"}</p>{last.plan_text && <p><b>Plan</b> {last.plan_text}</p>}
        {(last.amendments ?? []).map((x: any) => <p key={x.at} className="warn"><b>Corrected {dateWords(x.at)}:</b> {x.text}</p>)}</>}
      {s.show === "before" && <><ul>{a.check(s.eye).map((l, i) => <li key={i} className={/^Allergy:|^A reaction/.test(l) ? "bad" : undefined}>{l}</li>)}</ul>
        {last && <><h3>Last visit, {dateWords(last.date_of_service)}</h3><p><b>Assessment</b> {last.assessment_text || "none on file"}</p><p><b>Plan</b> {last.plan_text || "none on file"}</p>{(last.amendments ?? []).map((x: any) => <p key={x.at} className="warn"><b>Corrected {dateWords(x.at)}:</b> {x.text}</p>)}</>}
        <h3>Treatments</h3><TreatmentHistory rows={c.treatments} visit={enc} /></>}
      {s.show === "exam" && <LastExam exam={c.last_exam} open />}
      {s.show === "medicines" && <ul>{(c.medications ?? []).map((m: any) => <li key={m.med_id}><b>{m.name}</b>{m.eye ? ` ${m.eye}` : ""} {m.sig}</li>)}{!c.medications?.length && <li>{saidNone(c, "medications") ? "Takes none (asked)." : "None recorded."}</li>}</ul>}
      {s.show === "treatments" && <TreatmentHistory rows={c.treatments} visit={enc} />}
      {["oct", "photo", "field", "report"].includes(s.show) && !s.err && (!s.scans ? <p className="muted">Loading…</p> : <div className="pair">{s.scans.map((x) => <div key={x.s.study_id + x.eye}>
        <p><EyeTag eye={x.eye} big /> <b>{KINDS[x.s.kind]}</b> · {takenOn(x.s)}{x.newest ? "" : " · the one before"}</p>{x.imgs.map((i) => <ImageTile key={i.instance_id} i={i} urls={urls} get={get} big lean />)}
        {(x.s as any).read_status === "current" && (x.s as any).interpretation && <p>Read: {(x.s as any).interpretation}</p>}</div>)}</div>)}
    </section>);
}
