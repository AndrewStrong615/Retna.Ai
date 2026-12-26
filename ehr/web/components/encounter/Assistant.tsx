"use client";
// The assistant beside the doctor (lib/assistant): what was asked and answered, in the dictation card, and the record it opened.
// What was taken for a question is not in the dictated text, so every one stands here with its words and a way back.
import { EyeTag, ImageTile, KINDS, useLinks } from "@/components/Imaging";
import { TreatmentHistory } from "@/components/Treatments";
import { saidNone } from "@/components/ChartLists";
import { unsure } from "@/lib/assistant/answer";
import { bare } from "@/lib/assistant/ask";
import { chartOf } from "@/lib/speech/open";
import { canFace, takenOn, type useAssistant } from "@/lib/assistant/useAssistant";
import type { Fact } from "@/lib/encounter/adapter";
import { AskByPress } from "@/components/Demo";
import { DEMO } from "@/lib/api";
import { todays } from "@/lib/encounter/overTime";
import { dateWords } from "@/lib/time";
import { Found, writtenToday } from "./Found";
import { OverTime } from "./OverTime";
import { LastExam } from "./Unchanged";
import { useEffect, useRef, useState } from "react";
import { dialogOpen, shortcutBlocked } from "@/lib/keys";
import type { useDictation } from "@/lib/useDictation";

export type Helper = ReturnType<typeof useAssistant>;
const EXAMPLES = ["remind me to check the angle again (your own words come back below the dictation and before you sign)", "catch me up (the whole record on one page, by eye)", "what changed since the last visit? since the laser? in 2025?", "summarize the last three visits", "everything about the right eye", "what is still open? is she due for anything?", "how old is she? who saw her last? who is her primary care doctor? does she need an interpreter?", "last pressure, right eye?", "last vision?", "highest pressure? target pressure?", "pressure history, right eye (all years, with the drops and treatments)", "vision history", "show the patient the pressure (or the vision, the last OCT): the whole screen, large, only their own numbers and pictures", "what was the pressure before the laser? was the pressure ever above 30? how far apart were the injections?", "can she take Diamox? is timolol OK for her? (allergies, diseases, and when she had it)", "which pressure drops are left?", "last injection, left eye?", "corneal thickness?", "allergies? medications?", "injection check, left eye", "show the last OCT, left eye", "show the last visual field, photo or report", "show the last visit, the last exam or the treatments", "what is still missing?", "repeat, close"];

const WHY = { unknown: ["Not answered:", "It stays in your text."], "went on": ["Not answered:", "You went on speaking, so it stays in your text. Ask, then wait a moment."],
  part: ["Not answered:", "It could be part of a sentence, so it stays in your text."], hand: ["Please take it out of the text by hand:", ""],
  value: ["Put back into your text:", "A value came right behind it."], answered: ["Put back into your text:", "Somebody answered it."], eye: ["Said after your question:", "It stays in your text."] } as const;

const fileOf = (f: Fact) => `${f.file}${f.on ? ` (${dateWords(f.on)})` : ""}`;
/** One difference between what was said and the chart. It never says which of the two is right. */
export function FactLine({ f }: { f: Fact }) {
  return <><b>{f.about}{f.kind === "leaving" ? ":" : "."}</b> {f.said && <>Today: {f.said}. On file: </>}{fileOf(f)}</>;
}

type Mic = Pick<ReturnType<typeof useDictation>, "asking" | "question" | "unask">;
export const Svg = ({ d }: { d: string }) => <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={d} /></svg>;
const SPARK = "M12 3l1.9 5.6L19.5 10.5l-5.6 1.9L12 18l-1.9-5.6L4.5 10.5l5.6-1.9zM19 16v5M16.5 18.5h5";
export const STOP = "M7 7h10v10H7z", MIC = "M12 3a3 3 0 0 1 3 3v5a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3zM5 11a7 7 0 0 0 14 0M12 18v3";
const SOUND = "M4 9v6h4l5 4V5L8 9zM16.5 8.5a5 5 0 0 1 0 7M19 6a9 9 0 0 1 0 12", QUIET = "M4 9v6h4l5 4V5L8 9zM17 9.5l5 5M22 9.5l-5 5";

/** One button, one microphone, one place: the line with the microphone and the question box stands across the page and stays there while the page is scrolled; `words` (the dictation) stands
 *  right below it. What is said is written there, what is asked is answered: answers and records open below the words, or, once these are scrolled away, below the line. */
export function Assistant({ a, enc, live, off, mic, beside, made, words, button, start, once }: { a: Helper; enc: any; live: boolean; off: boolean; mic: Mic; beside: boolean; made: boolean; words: React.ReactNode; button: (first?: string, plain?: boolean) => React.ReactNode; start: () => void; /** the second press of a double click must not undo the first: what lies under the finger has changed meanwhile */ once: () => boolean }) {
  const [q, setQ] = useState(""), [shut, setShut] = useState(true), shown = useRef(""), now = useRef({ mic, on: false, open: false }), root = useRef<HTMLDivElement>(null), box = useRef<HTMLInputElement>(null), drop = useRef<HTMLDivElement>(null), line = useRef<HTMLDivElement>(null);
  // what was asked by voice stands in the box, where a misheard word can be corrected; what somebody is typing there stays
  useEffect(() => { const was = shown.current; if (a.said) { setQ((old) => (!old || old === was ? a.said : old)); shown.current = a.said; } }, [a.said]);
  // A = ask by voice; F9 = the same, also while the cursor is in a text box (a foot pedal set to it: at the slit lamp both hands are busy). Escape = never mind, and then it closes nothing
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") { if (!e.defaultPrevented && !dialogOpen()) { if (now.current.mic.unask()) e.preventDefault(); else if (now.current.open) setShut(true); else if (document.activeElement === box.current) box.current?.blur(); } } else if (((e.key.toLowerCase() === "a" && !shortcutBlocked(e)) || (e.key === "F9" && !shortcutBlocked(e, { allowTyping: true }))) && !e.shiftKey && now.current.on) { e.preventDefault(); now.current.mic.question(); } };
    addEventListener("keydown", k, true); return () => removeEventListener("keydown", k, true);
  }, []);
  const hears = mic.asking === "hearing", last = a.asked.at(-1), before = a.asked.slice(0, -1).reverse(), said = !!(a.left || a.note), open = a.mode !== "off" && (!!a.sheet || !shut); now.current = { mic, on: a.mode !== "off" && !off, open };
  // it opens for an answer and for whatever the page has to say about a question; "close" is answered by closing
  useEffect(() => { if (last) setShut(last.what === "close"); }, [last?.id, last?.lines.join()]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (said) setShut(false); }, [a.left, a.note]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (mic.asking) { setShut(false); setQ((old) => (old === shown.current ? "" : old)); } }, [mic.asking]);
  // a new note is what the doctor waits for: an old answer does not stay in front of it
  useEffect(() => { setShut(true); }, [made]);
  const clear = useRef(() => {}); clear.current = () => { if (a.sheet) a.close(); setShut(true); };
  // it ends above the bar with Stop and Sign, wherever the words above it end
  useEffect(() => {
    const d = drop.current; if (!open || !d) return;
    const fit = () => d.style.setProperty("--room", `${Math.max(260, innerHeight - d.getBoundingClientRect().top - 84)}px`), seen = new ResizeObserver(fit);
    fit(); seen.observe(line.current!.parentElement!); addEventListener("scroll", fit, { passive: true, capture: true }); addEventListener("resize", fit); return () => { seen.disconnect(); removeEventListener("scroll", fit, true); removeEventListener("resize", fit); };
  }, [open]);
  // the page took the cursor somewhere ("Edit field", "Go to first", Tab): never into something that lies under the panel, where it would be changed unseen. Again a moment later: the page may still be scrolling there
  useEffect(() => {
    let later = 0;
    const under = (t: Element) => { const r = t.getBoundingClientRect(), d = drop.current?.getBoundingClientRect(); if (d && t.isConnected && r.left < d.right && r.right > d.left && r.top < d.bottom && r.bottom > d.top - 80) clear.current(); };
    const f = (e: FocusEvent) => { const t = e.target as Element; clearTimeout(later); if (!now.current.open || !t.closest || root.current?.contains(t) || !t.closest(".paper, .margin, .onecol") || dialogOpen()) return; under(t); later = window.setTimeout(() => { if (document.activeElement === t) under(t); }, 450); };
    // an answer that was asked for aloud came down over the field somebody is typing in: the first letter puts it away
    const typed = (e: Event) => { const t = e.target as Element; if (now.current.open && t.closest?.(".paper, .margin, .onecol") && !root.current?.contains(t) && !dialogOpen()) under(t); };
    addEventListener("focusin", f); addEventListener("input", typed, true); return () => { clearTimeout(later); removeEventListener("focusin", f); removeEventListener("input", typed, true); };
  }, []);
  useEffect(() => { drop.current?.scrollTo(0, 0); }, [a.sheet?.show, a.sheet?.asked, last?.id]);
  // a press on the page behind it puts it away, unless a record is open or a word of the doctor still needs a decision. Beside the dictation it stays
  const stays = useRef(true); stays.current = !!a.sheet || said || !!mic.asking;
  useEffect(() => { const away = (e: PointerEvent) => { const t = e.target as Element; if (!stays.current && !root.current?.contains(t) && t.closest?.(".paper, .margin")) setShut(true); }; addEventListener("pointerdown", away); return () => removeEventListener("pointerdown", away); }, []);
  // words that were taken for a question can be put back, also after it was turned off
  const back = (x: (typeof a.asked)[number]) => x.pressed ? null : x.back ? <span className="muted"> put {x.voice ? "" : "back "}at the end of the text</span> : <button className="mini" onClick={() => a.putBack(x.id)} disabled={off} data-testid="not-asked">Not a question: put the words {x.voice ? "into the text" : "back"}</button>;
  const earlier = (rows: typeof before) => rows.length > 0 && <details data-testid="asked-before"><summary>Asked before ({rows.length})</summary><ul>{rows.map((x) => <li key={x.id}>“{x.words}” {x.lines.join(" · ")} {back(x)}</li>)}</ul></details>;
  const on = () => { if (!once()) return; a.setMode(a.first()); if (!live && !made) start(); if (!matchMedia("(pointer: coarse)").matches) requestAnimationFrame(() => box.current?.focus()); };
  if (a.mode === "off") return <div className="helper off" data-testid="assistant" data-mode="off" ref={root}>
    <div className="askrow"><div className="askbar">{live && button()}
      <button className={live ? "" : "primary micb"} onClick={on} disabled={off} data-testid="assistant-on"><Svg d={live || made ? SPARK : MIC} /> {live || made ? "Turn on the assistant" : "Start the assistant"}</button>
      <span className="muted tell">{live ? "What you say is written. Questions are not answered." : made ? "It answers questions about this patient." : "One microphone: it writes what you say and answers what you ask."}</span>
      {!live && button(made ? undefined : a.typed ? "Go on dictating" : "Only dictate", !made)}</div></div>
    {words}
    <div className="askmore">{earlier(a.asked.filter((x) => !x.pressed).reverse())}<Differs a={a} /></div></div>;
  const quick = (text: string, words: string, id: string) => <button onClick={() => a.type(words)} data-testid={id}>{text}</button>;
  const quicks = <>{quick("Catch me up", "catch me up", "story-open-button")}{quick("What changed?", "what changed since the last visit", "since-button")}{quick("Still open?", "what is still open", "still-open-button")}
    {a.years && quick("Over time", "pressure history", "over-open")}{a.injected && <button onClick={() => a.open("before")} data-testid="injection-check">Injection check</button>}</>;
  return (
    <div className="helper" data-testid="assistant" data-mode={a.mode} ref={root}>
      <div className="askrow" ref={line}><form className={"askbar" + (hears ? " hears" : "") + (live ? " live" : "")} onSubmit={(e) => { e.preventDefault(); if (q.trim()) { a.type(q); setQ(""); } }}>
        {button()}
        <span className="askbox"><Svg d={SPARK} />
        <input ref={box} value={q} onChange={(e) => { setQ(e.target.value); if (e.target.value) setShut(false); }} onClick={() => setShut(false)} onFocus={(e) => { if (q && q === shown.current) e.target.select(); }} autoComplete="off" aria-controls={open ? "ask-drop" : undefined} maxLength={300} aria-label="Ask about this patient" placeholder={hears ? "Listening: ask now" : `Ask about ${enc.first_name}, out loud or typed`} data-testid="ask-box" />
        {/* one button: with a question in the box it sends it, else the next words are the question */}
        {q.trim() && q !== shown.current && !hears ? <button className="primary" data-testid="ask-go">Ask</button>
          : <button type="button" className={"voice" + (hears ? " rec" : "")} aria-pressed={hears} onClick={(e) => { if (e.detail < 2) mic.question(); }} disabled={off || mic.asking === "opening"} aria-label="Ask by voice" title="Your next words are a question, not dictated. Key A. F9 works while you type, too: set a foot pedal to it." data-testid="ask-voice" data-asking={mic.asking}>{hears ? "Listening…" : mic.asking === "opening" ? "Opening…" : mic.asking === "reading" ? "Reading…" : "Ask"}</button>}</span>
        <button type="button" className="ic" aria-pressed={a.mode === "aloud"} onClick={() => a.setMode(a.mode === "aloud" ? "screen" : "aloud")} title={a.mode === "aloud" ? "Answers are read aloud, and the patient hears them. Press for silent answers." : "Answers stay on the screen. Press to have them read aloud."} aria-label="Read answers aloud" data-testid="assistant-sound"><Svg d={a.mode === "aloud" ? SOUND : QUIET} /><span aria-hidden="true">{a.mode === "aloud" ? "Aloud" : "Silent"}</span></button>
        <button type="button" className="ic txt" onClick={() => { if (!once()) return; mic.unask(); a.setMode("off"); if (q === shown.current) setQ(""); requestAnimationFrame(() => root.current?.querySelector<HTMLButtonElement>("[data-testid=assistant-on]")?.focus()); }} title={live ? "Questions are not answered any more. The dictation goes on." : undefined} data-testid="assistant-off">Turn off</button>
      </form></div>
      {words}
      {/* above the answers, never under one: what differs from the chart must be read before "Seen" is pressed. The buttons stand before it, so that a new line moves none of them */}
      <div className="askmore">{!made && <div className="quick">{quicks}</div>}<Differs a={a} exam={enc.context?.last_exam?.on} /></div>
      <div className={"askzone" + (beside ? " beside" : "")}>
      {open && <div className="askdrop" id="ask-drop" role="region" aria-label="The assistant’s answer" ref={drop} data-testid="ask-drop">
        <div className="quick">{made && quicks}
          {!a.sheet && <button className="shutit" onClick={(e) => { a.close(); setShut(true); if (!e.detail) box.current?.focus(); }} data-testid="ask-close">Close</button>}</div>
        {(hears || mic.asking === "reading") && <p className="hearing" role="status">{hears ? <>Listening. Ask, then pause. {live && "This is not dictated; the dictation goes on afterwards. "}<button className="mini" onClick={mic.unask} data-testid="ask-never">Never mind</button></> : "Reading your question…"}</p>}
        {last ? <div aria-live={a.mode === "screen" || last.pressed ? "polite" : "off"}>{last.lines.map((l, i) => <p key={i} className={"ans" + (a.sheet && l.startsWith("On the screen") ? " sr" : "")} data-testid="answer">{l}</p>)}<p className="q small">You asked: “{last.words}” {back(last)}</p></div>
          : !hears && <p className="muted">Just ask while the microphone is on: “What was her last pressure?” If a question stays in your text, begin it with “Chart”, or press Ask first. Or type it.{a.mode === "aloud" && " Short answers are read aloud, and the patient hears them."}</p>}
        {a.left && <p className="small warn" role="status" data-testid="not-understood">{WHY[a.left.why][0]} “{a.left.words}” {WHY[a.left.why][1]} {(a.left.q || a.left.why === "eye") && <button className="mini" onClick={a.answerLeft} disabled={off} data-testid="answer-left">{a.left.q?.what === "remind" ? "Keep it as a reminder, take it out of the text" : a.left.q ? a.left.why === "unknown" ? "Look it up, take it out of the text" : "Answer it, take it out of the text" : "It belonged to the question: take it out"}</button>}{a.left.also && <> Not answered either, and still in your text: {a.left.also.map((x) => `“${x}”`).join(", ")}.</>}</p>}
        {a.note && <p className="small warn" role="status" data-testid="assistant-note">{a.note}</p>}
        {a.sheet && <RecordSheet a={a} enc={enc} close={() => { a.close(); setShut(true); }} />}
        {DEMO && <AskByPress a={a} live={live} />}
        {earlier(before)}
        {!a.sheet && <details><summary>What it understands</summary><p>Any question about this patient, typed above, asked after a press on Ask (A, or F9 while the cursor is in a text box: a foot pedal can be set to F9), or said while you dictate (“When did she stop timolol?”, or beginning with “Chart”): it shows the entries of the record that hold those words. Answered aloud:</p><ul>{EXAMPLES.map((e) => <li key={e}>{e}</li>)}</ul><p className="muted">It reads this chart only. It writes nothing into the note and sends nothing.</p></details>}
      </div>}
      </div>
    </div>);
}

export const REMINDERS = "You asked to be reminded";
export const LEAVING = "Before the patient leaves";
/** Until "Done", also when the assistant was turned off or the note is signed: a promise still stands. */
export const Reminders = ({ a }: { a: Helper }) => !a.reminders.length ? null : <section className="asst facts" aria-labelledby="reminders"><h3 id="reminders">{REMINDERS}</h3><ul>{a.reminders.map((r) => <li key={r.id} data-testid="reminder">{r.text}<span className="acts"><button className="mini" onClick={(e) => { if (e.detail < 2) a.reminded(r.id); }} data-testid="reminder-done">Done</button></span></li>)}</ul></section>;
/** What was said and the chart says otherwise, and what is still open while the patient is here. It stands below the dictated text: above it, a new line pushed the text box away under the hand. */
export function Differs({ a, exam }: { a: Helper; exam?: string }) {
  const mine = <Reminders a={a} />;
  if (a.mode === "off") return mine;      // turned off, a promise still stands
  const seen = (f: Fact) => <button className="mini" onClick={(e) => { if (e.detail < 2) a.dismiss(f); }} data-testid="fact-seen">Seen</button>, differs = a.facts.filter((f) => f.kind !== "leaving"), open = a.facts.filter((f) => f.kind === "leaving"), live = a.mode === "screen" ? "polite" : "off";
  return <>{mine}{differs.length > 0 && <ul className="asst facts" aria-label="Differs from the chart" aria-live={live}>{differs.map((f) => <li key={f.id} data-testid="fact"><FactLine f={f} />
    <span className="acts">{exam && f.on === exam && /^(?:Right|Left) eye, (?!last)/.test(f.about) && <button className="mini" onClick={() => a.open("exam")}>Show that exam</button>}{/^(?:Last injection|Earlier treatment)$/.test(f.about) && <button className="mini" onClick={() => a.open("treatments")}>Show the treatments</button>}
      {seen(f)}</span></li>)}</ul>}
    {open.length > 0 && <section className="asst facts" aria-labelledby="leaving"><h3 id="leaving">{LEAVING}</h3><ul aria-live={live}>{open.map((f) => <li key={f.id} data-testid="leaving"><FactLine f={f} /><span className="acts">{seen(f)}</span></li>)}</ul></section>}</>;
}

const TITLE = { visit: "Last visit", exam: "Last exam", medicines: "Medications", treatments: "Treatments", oct: "OCT", photo: "Photos", field: "Visual fields", report: "Outside reports", before: "Before the injection", found: "Found in this record", pressures: "Over time", visions: "Over time" };
/** The record that was asked for, below the line it was asked in. "Chart, close", Escape or the button closes it. The dictation goes on. */
function RecordSheet({ a, enc, close }: { a: Helper; enc: any; close: () => void }) {
  const s = a.sheet!, { urls, get } = useLinks(), c = enc.context ?? {}, last = c.previous?.[0], doubt = unsure(enc);
  return (
    <section className="asheet" role="region" aria-label={TITLE[s.show]} data-testid="record-sheet" data-show={s.show}>
      <div className="head"><h2>{TITLE[s.show]}{s.eye && ` · ${s.eye === "OD" ? "right eye" : "left eye"}`} <span className="muted small">{enc.last_name}, {enc.first_name} · {enc.dob}</span></h2><span className="acts">{canFace(s, enc) && <button onClick={a.face} title="Large and in plain words, over the whole screen: no name, no note, nobody else's list" data-testid="show-patient">Show the patient</button>} <button onClick={close} data-testid="record-close">Close</button></span></div>
      {doubt && <p className="bad">{doubt}</p>}
      {s.err && <p className="bad" role="alert">{s.show === "found" ? "The question could not be looked up" : s.show === "pressures" || s.show === "visions" ? "The earlier visits could not be loaded" : "The scans could not be loaded"}: {s.err}</p>}
      {s.show === "found" && !s.err && <Found asked={s.asked!} above={a.asked.length > 0 && bare(a.asked.at(-1)!.words) === s.asked} look={s.look} ask={a.type} chart={chartOf(c)} now={(eye, of) => { if (of === "pupils" || of === "back") return writtenToday(of === "pupils" ? ["pupils"] : ["vitreous", "macula", "vessels", "periphery"], eye, a.noted, enc.findings); const v = todays(enc.findings, a.noted, eye, enc.date_of_service, enc.encounter_id); return v && [of === "iop" && v.iop && `pressure ${v.iop}`, of === "va" && v.va_cc && `vision with correction ${v.va_cc}`, of === "va" && v.va_sc && `vision without correction ${v.va_sc}`].filter(Boolean).join(", "); }} />}
      {(s.show === "pressures" || s.show === "visions") && !s.err && (s.over ? <OverTime over={s.over} eye={s.eye} m={s.show === "visions" ? "va" : "iop"} setM={a.draw} enc={enc} noted={a.noted} /> : <p className="muted">Loading…</p>)}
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
