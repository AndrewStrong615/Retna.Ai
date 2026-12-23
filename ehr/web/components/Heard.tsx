"use client";
// Under the dictated text: what needs a decision before a note is made of it (lib/speech/open.ts), one row each, and the names that were written from the
// patient's chart although something else was heard, with a way back. Nothing to say = nothing on the page. Used by both visit screens.
import { useRef } from "react";
import { placeKey, placeOf, put, type Question } from "@/lib/speech/open";
import type { useDictation } from "@/lib/useDictation";

type Dict = ReturnType<typeof useDictation>;
export function Heard({ dict, text, from = 0, setText, box, off }: { dict: Dict; text: string; from?: number; setText: (t: string) => void; box: () => HTMLTextAreaElement | null; off?: boolean }) {
  const sound = useRef<AudioContext | null>(null);
  const open = dict.asks(text, from), all = dict.wrote.map((w) => ({ w, at: placeOf(text, w) })).filter(({ w, at }) => at !== null && (at < 0 ? text.slice(from).includes(w.name) : at >= from));
  const wrote = all.filter(({ w }) => !w.eye), eyes = all.filter(({ w }) => w.eye);
  if (!open.length && !wrote.length && !eyes.length) return null;
  const back = ({ w, at }: (typeof all)[number]) => { const t = put(text, { start: at!, end: at! + w.name.length }, w.heard); dict.keep(placeKey(t, at!, at! + w.heard.length), w); setText(t); };
  const play = (audio: Float32Array) => {
    void sound.current?.close(); const ctx = (sound.current = new AudioContext()), b = ctx.createBuffer(1, audio.length, 16000), s = ctx.createBufferSource();
    b.copyToChannel(new Float32Array(audio), 0); s.buffer = b; s.connect(ctx.destination); s.start();
  };
  const type = (q: Question) => { const b = box(); if (b) { b.focus(); b.setSelectionRange(q.start, q.end); } };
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
    </ul>
  );
}
