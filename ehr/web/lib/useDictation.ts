"use client";
// Live dictation: microphone -> 16 kHz samples -> in-browser Whisper (worker).
// Whisper is not a streaming model, so the current segment is re-transcribed while it grows (shown as grey "partial" text) and
// committed at a PAUSE (lib/speech/cut.ts) or on Stop: a piece that begins in the middle of speech loses whole sentences.
// Speech that got no words is never passed over: MISSING stands in the text at its place until the physician has dealt with it (components/Heard.tsx).
// A drug name that was misheard is written only when it is on this patient's chart (`wrote` says what was heard); all others are asked about there.
// `pending` = words may still arrive: the microphone is on (or being opened, or the model is loading), or a committed segment has no text yet.
// Whoever signs, makes the note or leaves must wait for it: the last words come AFTER Stop.
import { useCallback, useEffect, useRef, useState } from "react";
import { cutAt, FPS, FRAME, lastPause, levels, pauseAt, RATE, speechLevel, spoken } from "./speech/cut.ts";
import { mark, MISSING, put, questions } from "./speech/open.ts";
import { findNames } from "./speech/names.ts";
import { wordList } from "./speech/prompt.ts";

const NO_ANSWER_MS = 90000;   // the speech engine said nothing at all for this long while words are due: it hangs

// Linear-interpolation resampling from the microphone's rate (often 44.1 or 48 kHz) to 16 kHz.
function resample(x: Float32Array, from: number): Float32Array {
  if (from === RATE) return new Float32Array(x);
  const out = new Float32Array(Math.floor((x.length * RATE) / from));
  for (let i = 0; i < out.length; i++) {
    const pos = (i * from) / RATE, j = Math.floor(pos), f = pos - j;
    out[i] = x[j] * (1 - f) + (x[j + 1] ?? x[j]) * f;
  }
  return out;
}

export type Wrote = { heard: string; name: string };
type Lost = { at: number; from: number; to: number };
type Piece = { audio: Float32Array; text: string | null; lost: Lost[]; said: number; limit: number; seen?: boolean };   // said = when it began; seen = a preview answers for it

export function useDictation(onCommit: (text: string) => void) {
  const [status, setStatus] = useState<"idle" | "loading" | "listening" | "error">("idle");
  const [progress, setProgress] = useState(0);
  const [partial, setPartial] = useState("");
  const [error, setError] = useState("");
  const worker = useRef<Worker | null>(null);
  const audio = useRef<{ ctx: AudioContext; stream: MediaStream; node: ScriptProcessorNode } | null>(null);
  const segment = useRef<Float32Array[]>([]);
  const loud = useRef<number[]>([]);                      // loudness of the growing segment ...
  const room = useRef<number[]>([]);                      // ... and of the last minute, to tell speech from the noise of the room
  const chart = useRef<string[]>([]), words = useRef("");
  const [clips, setClips] = useState<Record<string, Float32Array>>({});   // the sound of passages without words, by their mark; in memory only
  const [kept, setKept] = useState<Set<string>>(new Set());   // "leave as it is"
  const voice = useRef(0);                                // how loud this person speaks: quieter sounds without words are the room, not a lost passage
  const [wrote, setWrote] = useState<Wrote[]>([]);
  const shown = useRef("");                               // the grey text on the screen
  const look = useRef<{ id: number; end: number; ms: number; at: number; text?: string; lost?: Lost[] } | null>(null);   // the last preview: up to which frame, and its answer
  const busy = useRef(false);
  const seq = useRef(0);
  const due = useRef(new Map<number, Piece>());   // committed segments in the order they were spoken; text null = none yet
  const [waiting, setWaiting] = useState(0);              // how many of them (for the page)
  const run = useRef(0);                                  // counts Start and Stop: a microphone that opens after Stop is closed again
  const watch = useRef<number | null>(null);
  const timer = useRef<number | null>(null);
  const ready = useRef(false);

  const see = (t: string) => { shown.current = t; setPartial(t); };
  // One finished piece goes into the dictation: names from this patient's chart written, passages without words marked.
  const write = ({ audio: sound, text, lost, said: began, limit }: Piece) => {
    const lv = levels(sound), loudness = (from: number, to: number) => { const v = lv.slice(Math.floor(from * FPS), Math.ceil(to * FPS)).filter((x) => x > limit).sort((a, b) => a - b); return v[Math.floor(v.length * 0.8)] ?? 0; };
    const words = text ?? "", all = loudness(0, Infinity);
    if (words) voice.current = Math.max(voice.current * 0.8, all);
    let out = "", from = 0; const sounds: Record<string, Float32Array> = {};
    for (const l of lost) {
      if (loudness(l.from, l.to) < 0.25 * voice.current) continue;
      const m = mark(began + l.from * 1000);
      out += words.slice(from, l.at) + ` ${m} `; from = l.at; sounds[MISSING.exec(m)![1]] = sound.slice(Math.max(0, Math.floor((l.from - 0.7) * RATE)), Math.ceil((l.to + 0.7) * RATE));
    }
    out = (out + words.slice(from)).replace(/ +/g, " ").replace(/ ,/g, ",").trim();
    if (!out) return;
    const names = findNames(out.replace(new RegExp(MISSING, "g"), (m) => ".".repeat(m.length)), chart.current).filter((n) => n.known);
    for (const n of [...names].reverse()) out = put(out, n, n.options[0]);
    if (names.length) setWrote((w) => [...w, ...names.map((n) => ({ heard: n.heard, name: n.options[0] }))]);
    if (Object.keys(sounds).length) setClips((c) => ({ ...c, ...sounds }));
    onCommit(out);
  };
  const settle = () => {
    for (const [id, p] of due.current) {   // in the order they were spoken
      if (p.text === null) break;
      due.current.delete(id); write(p);
    }
    setWaiting(due.current.size); alarm(); see("");
  };

  // Every sign of life from the worker starts the clock again; it only runs while words are due.
  const alarm = () => { if (watch.current) clearTimeout(watch.current); watch.current = due.current.size ? window.setTimeout(() => fail("the speech engine does not answer"), NO_ANSWER_MS) : null; };
  // The speech engine is gone: stop listening and say so, also that words are missing when they are. The box still takes typing.
  const fail = (why: string) => {
    const lost = due.current.size > 0 || segment.current.length > 0;
    if (shown.current) onCommit(`${shown.current} ${mark(Date.now())}`);   // what was already on the screen is kept, and the place marked
    run.current++; busy.current = false; ready.current = false; segment.current = [];
    stopAudio();
    worker.current?.terminate(); worker.current = null;
    due.current.clear(); setWaiting(0); alarm(); see("");
    setError(why + (lost ? ". Your last words may be missing" : "")); setStatus("error");
  };

  const getWorker = useCallback(() => {
    if (!worker.current) {
      worker.current = new Worker(new URL("./whisper.worker.ts", import.meta.url), { type: "module" });
      worker.current.onmessage = (e) => {
        const m = e.data;
        alarm();
        if (m.type === "error") {
          fail(/fetch|network|load/i.test(m.message) ? "the speech model could not be loaded (check the connection to the server)" : m.message);
        }
        if (m.type === "loading") setProgress(Math.round(m.progress ?? 0));
        if (m.type === "ready") {
          ready.current = true;
          setStatus((s) => (s === "loading" ? "listening" : s));
        }
        if (m.type === "text") {
          busy.current = false;
          const p = due.current.get(m.id), l = look.current;
          if (l && l.id === m.id) { l.ms = performance.now() - l.at; l.text = m.text; l.lost = m.lost ?? []; }
          if (p?.seen && m.lost?.length) { p.seen = false; ask(m.id, p.audio, p.limit, true); }   // the preview missed something: listen again, properly
          else if (p) { p.text = m.text; p.lost = m.lost ?? []; settle(); }
          else if (!due.current.size && l?.id === m.id) see(m.text);
        }
      };
      worker.current.onerror = () => fail("the speech engine could not be started");
      worker.current.postMessage({ id: 0 }); // start loading the model
    }
    return worker.current;
  }, [onCommit]);

  const flatten = () => {
    const parts = segment.current;
    const out = new Float32Array(parts.reduce((n, p) => n + p.length, 0));
    let o = 0;
    for (const p of parts) (out.set(p, o), (o += p.length));
    return out;
  };

  const ask = (id: number, samples: Float32Array, limit: number, final: boolean) => {
    busy.current = true; const audio = samples.slice();   // a copy: the sound is kept until its words are there
    worker.current!.postMessage({ id, audio, prompt: words.current, limit, final }, [audio.buffer]);
  };
  // Hears the growing segment again (a preview), or commits its first `frames` (all of it by default).
  const send = (commit: boolean, frames = Infinity) => {
    const all = flatten(), limit = speechLevel(room.current), l = look.current, lv = loud.current;
    if (!commit) {   // only when the engine has nothing else to do, and not so often that the last words would have to wait for it. It ends in a pause, so that the piece can be cut there and this answer kept.
      if (busy.current || !ready.current || (l && performance.now() - l.at < 1.5 * l.ms)) return;
      const heard = l?.end ?? 0; frames = lastPause(lv, limit);
      if (spoken(lv, limit, heard, frames) < 0.3) { if (spoken(lv, limit, heard) < (heard ? 5 : 1.5)) return; frames = lv.length; }   // no pause for a while: up to now
    }
    const cut = Math.min(all.length, frames * FRAME), end = Math.min(lv.length, frames);
    const samples = all.slice(0, cut), id = ++seq.current;
    if (commit) {
      const rest = all.slice(cut);
      segment.current = rest.length ? [rest] : []; loud.current = levels(rest); look.current = null;
      // silence is not sent: the model invents words for it. A last short word is speech.
      if (spoken(levels(samples), limit) < 0.06 && !(samples.length < RATE / 2 && samples.some((x) => Math.abs(x) > 0.02))) { if (!due.current.size) see(""); return; }
      const p: Piece = { audio: samples, text: null, lost: [], limit, said: Date.now() - (all.length / RATE) * 1000 };
      if (l && l.end <= end && spoken(lv, limit, l.end, end) < 0.06) {   // a preview has already heard every word of it (or is about to): no second pass, no second wait
        p.seen = l.text == null;
        if (p.seen) { due.current.set(l.id, p); setWaiting(due.current.size); alarm(); return; }
        if (!l.lost!.length) { p.text = l.text ?? ""; due.current.set(l.id, p); settle(); return; }
      }
      due.current.set(id, p); setWaiting(due.current.size); alarm();
    } else look.current = { id, end, ms: 0, at: performance.now() };
    ask(id, samples, limit, commit);
  };

  const hearing = (x: Float32Array, from: number) => {
    const s = resample(x, from); segment.current.push(s);
    const have = segment.current.reduce((n, p) => n + p.length, 0), done = loud.current.length * FRAME;
    if (have - done < FRAME) return;
    const fresh = levels(tail(have - done)); loud.current.push(...fresh); room.current.push(...fresh); if (room.current.length > 60 * FPS) room.current.splice(0, room.current.length - 60 * FPS);
  };
  const tail = (n: number) => {   // the last n samples
    const out = new Float32Array(n);
    for (let i = segment.current.length - 1, left = n; i >= 0 && left > 0; i--) { const p = segment.current[i], k = Math.min(left, p.length); out.set(p.subarray(p.length - k), left - k); left -= k; }
    return out;
  };
  const tick = () => {
    const lv = loud.current, limit = speechLevel(room.current);
    if (spoken(lv, limit) < 0.06 && lv.length > 2 * FPS) {   // nobody has spoken yet: keep only the last second
      const all = flatten(), keep = all.slice((lv.length - FPS) * FRAME); segment.current = [keep]; loud.current = levels(keep); look.current = null; return;
    }
    const cut = cutAt(lv, limit), at = look.current?.end ?? 0;
    if (cut) send(true, at >= 7 * FPS && pauseAt(lv, limit, at) >= 0.2 ? at : cut);   // rather at the pause up to which the words are already there
    else send(false);
  };

  const start = useCallback(async () => {
    const mine = ++run.current;
    try {
      getWorker();
      setStatus(ready.current ? "listening" : "loading"); // audio is kept while the model loads
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } });
      if (mine !== run.current) { stream.getTracks().forEach((t) => t.stop()); return; }   // Stop was pressed (or it failed) while the browser was asking
      const ctx = new AudioContext(); // the device's own rate; resampled to 16 kHz below
      const node = ctx.createScriptProcessor(4096, 1, 1);
      node.onaudioprocess = (e) => hearing(e.inputBuffer.getChannelData(0), ctx.sampleRate);
      ctx.createMediaStreamSource(stream).connect(node);
      node.connect(ctx.destination);
      audio.current = { ctx, stream, node };
      segment.current = []; loud.current = []; look.current = null;
      timer.current = window.setInterval(tick, 300);
    } catch (err: any) {
      if (mine !== run.current) return;
      setError(err?.name === "NotAllowedError" ? "microphone permission was denied" : "microphone not available");
      setStatus("error");
    }
  }, [getWorker]);

  function stopAudio() {
    if (timer.current) clearInterval(timer.current);
    timer.current = null;
    audio.current?.node.disconnect();
    audio.current?.stream.getTracks().forEach((t) => t.stop());
    audio.current?.ctx.close();
    audio.current = null;
  }

  const stop = useCallback(() => {
    run.current++;
    stopAudio();
    if (worker.current) send(true);
    setStatus((s) => (s === "error" ? s : "idle"));
  }, []);

  useEffect(() => () => { run.current++; stopAudio(); if (watch.current) clearTimeout(watch.current); worker.current?.terminate(); }, []);
  const pending = status === "listening" || status === "loading" || waiting > 0;
  /** The names on this patient's chart: expected by the model, and the only ones written without asking. */
  const tell = useCallback((names: string[]) => { chart.current = names; words.current = wordList(names); }, []);
  /** What still needs a decision in `text` from the place `from` on, before a note is made of it. */
  const asks = (text: string, from = 0) => questions(text, chart.current, kept).filter((q) => q.end > from);
  const keep = (heard: string, undone?: Wrote) => { setKept((k) => new Set(k).add(heard.toLowerCase())); if (undone) setWrote((w) => w.filter((x) => x !== undone)); };
  return { status, progress, partial, error, pending, clips, wrote, tell, asks, keep, start: () => (setError(""), start()), stop };
}
