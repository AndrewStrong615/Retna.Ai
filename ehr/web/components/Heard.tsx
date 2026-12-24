"use client";
// Under the dictated text: what needs a decision before a note is made of it (lib/speech/open.ts), one row each, and the names that were written from the
// patient's chart although something else was heard, with a way back. Last, words that are no words (lib/speech/unknown.ts): only named; a press goes to the word,
// in the note once it stands there. Nothing to say = nothing on the page. Used by both visit screens.
import { useRef } from "react";
import type { Note } from "@/lib/encounter/model";
import { noRepeat } from "@/lib/keys";
import { placeKey, placeOf, put, type Question } from "@/lib/speech/open";
import type { Unknown } from "@/lib/speech/unknown";
import type { useDictation } from "@/lib/useDictation";

type Dict = ReturnType<typeof useDictation>;
/** The wait for the speech model, said in words: a bare percentage beside an empty box looks broken, most of all after Stop. */
export function SpeechLoading({ dict }: { dict: Pick<Dict, "status" | "progress" | "fetching" | "pending"> }) {
  if (!dict.fetching) return null;
  const files = dict.progress > 0 && dict.progress < 99;   // kept on the device after the first time: then nothing is counted
  return <p className="small" role="status" data-testid="speech-loading"><b>{files ? `Getting speech ready: ${dict.progress}%.` : "Speech is starting…"}</b>{files && " About 95 MB, only the first time on this device."}
    {dict.status === "loading" ? " Keep talking: your words are kept and appear below as soon as it is ready." : dict.pending ? " What you said is kept and appears below as soon as it is ready. Stay on this page." : " You can start speaking already."}</p>;
}

export function Heard({ dict, text, from = 0, note, setText, box, off }: { dict: Dict; text: string; from?: number; note?: Note | null; setText: (t: string) => void; box: () => HTMLTextAreaElement | null; off?: boolean }) {
  const sound = useRef<AudioContext | null>(null);
  const open = dict.asks(text, from), all = dict.wrote.map((w) => ({ w, at: placeOf(text, w) })).filter(({ w, at }) => at !== null && (at < 0 ? text.slice(from).includes(w.name) : at >= from));
  const wrote = all.filter(({ w }) => !w.eye), eyes = all.filter(({ w }) => w.eye);
  // once the note is made only what stands in it counts, and what was said since
  const said = (v: unknown): string => typeof v === "string" ? v : v && typeof v === "object" ? Object.values(v).map(said).join("\n") : "", holds = note ? said([note.findings, note.follow_up, note.medications, note.orders]) : "";
  const whole = (w: string) => new RegExp(`(?<!\\p{L})${w}(?!\\p{L})`, "iu");
  const old = (u: Unknown) => !!note && u.start < (from || Infinity);   // a dictation changed since: `from` is 0, and only the note counts until it is made again
  const strange = dict.strange(text).filter((u) => !old(u) || whole(u.word).test(holds)).filter((u, i, all) => all.findIndex((x) => x.word.toLowerCase() === u.word.toLowerCase()) === i);
  if (!open.length && !wrote.length && !eyes.length && !strange.length) return null;
  const go = (u: Unknown) => {
    const word = whole(u.word), b = box(), inNote = old(u) ? [...document.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>("textarea, input")].find((e) => e !== b && !e.disabled && word.test(e.value)) : null;
    const at = inNote ? inNote.value.search(word) : u.start;
    show(inNote ?? b, at, at + u.word.length);
  };
  const back = ({ w, at }: (typeof all)[number]) => { const t = put(text, { start: at!, end: at! + w.name.length }, w.heard); dict.keep(placeKey(t, at!, at! + w.heard.length), w); setText(t); };
  const play = (audio: Float32Array) => {
    void sound.current?.close(); const ctx = (sound.current = new AudioContext()), b = ctx.createBuffer(1, audio.length, 16000), s = ctx.createBufferSource();
    b.copyToChannel(new Float32Array(audio), 0); s.buffer = b; s.connect(ctx.destination); s.start();
  };
  // the caret first: on focus the browser scrolls to it, and a long text shows the place
  const show = (el: HTMLInputElement | HTMLTextAreaElement | null | undefined, start: number, end: number) => { if (!el) return; el.closest("details")?.setAttribute("open", ""); el.setSelectionRange(start, start); el.blur(); el.focus(); el.setSelectionRange(start, end); el.scrollIntoView({ block: "center" }); };
  const type = (q: Question) => show(box(), q.start, q.end);
  return (
    <ul className="heard" data-testid="heard">
      {open.map((q) => q.kind === "missing"
        ? <li key={"m" + q.start} className="ask" role="alert" data-testid="heard-missing"><span><b>Some words were not written down</b> {q.time && ` (${q.time})`}</span>
            {dict.clips[q.time] && <button onClick={() => play(dict.clips[q.time])}>Play</button>}
            <button onClick={() => type(q)} disabled={off}>Type them</button>
            <button onClick={() => setText(put(text, q, ""))} disabled={off}>Nothing missing</button></li>
        : <li key={"n" + q.start} className="ask" data-testid="heard-name"><span>{q.before}<b>“{q.heard}”</b>{q.after}: which drug?</span>
            {q.options.map((o) => <button key={o} onClick={() => setText(put(text, q, o))} disabled={off}>{o}</button>)}
            <button onClick={() => dict.keep(placeKey(text, q.start, q.end))} disabled={off}>Leave as it is</button></li>)}
      {wrote.map(({ w, at }, i) => <li key={"w" + i} data-testid="heard-wrote"><span>Wrote <b>{w.name}</b> (on the chart), heard “{w.heard}”</span>
        {at! >= 0 ? <button onClick={() => back({ w, at })} disabled={off}>Put back</button>
          : <span className="muted small">If that is wrong, change it in the text.</span>}</li>)}
      {eyes.length > 0 && <li data-testid="heard-eyes"><span className="all">Misheard eye words, corrected. Press one to put back what was heard.</span>
        {eyes.map((x, i) => x.at! < 0 ? <span key={"e" + i} className="muted small"><b>{x.w.name}</b> heard “{x.w.heard}” (said more than once: change it in the text)</span> : <button key={"e" + i} onClick={() => back(x)} disabled={off} aria-label={`${x.w.name}: put back “${x.w.heard}”`}><b>{x.w.name}</b> heard “{x.w.heard}”</button>)}</li>}
      {strange.length > 0 && <li data-testid="heard-strange"><span className="lead">Not sure I heard:</span>
        {strange.map((u) => <button key={u.word} className="link" onMouseDown={(e) => e.preventDefault()} onKeyDown={noRepeat} onClick={() => go(u)} disabled={off} aria-label={`${u.word}: go to it`}>{u.word}</button>)}</li>}
    </ul>
  );
}
