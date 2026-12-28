"use client";
// Live dictation: microphone -> 16 kHz samples -> in-browser Whisper (worker).
// Whisper is not a streaming model, so the current segment is re-transcribed while it grows (shown as grey "partial" text) and
// committed at a PAUSE (lib/speech/cut.ts) or on Stop: a piece that begins in the middle of speech loses whole sentences.
// Speech that got no words is never passed over: MISSING stands in the text at its place until the physician has dealt with it (components/Heard.tsx).
// A drug name that was misheard is written only when it is on this patient's chart (`wrote` says what was heard); all others are asked about there.
// A misheard eye word is written when only one can be meant (lib/speech/eyewords.ts), also in `wrote`.
// `pending` = words may still arrive: the microphone is on (or being opened, or the model is loading), or a committed segment has no text yet.
// Whoever signs, makes the note or leaves must wait for it: the last words come AFTER Stop.
// `assist` (lib/assistant, off unless built in and chosen): a question to it is taken out of the passage before it is written. While its voice speaks nothing is
// cut or previewed; what the microphone took in meanwhile is a piece of its own (`own`): a trace of the voice = dropped, words after a voice the microphone does not hear = written, anything else = a mark with its sound (assistant/own.ts).
// `question` = "Ask by voice" (assistant/press.ts): from the press to the pause behind the question is a piece of its own that is answered and not dictated. With the
// dictation off the microphone opens for that piece only; `status` and `pending` are about dictated words and do not change for it.
import { useCallback, useEffect, useRef, useState } from "react";
import { cutNow, faintLevel, FPS, FRAME, lastPause, levels, nobody, pauseAt, quietest, RATE, speechLevel, spoken } from "./speech/cut.ts";
import { endsAsking } from "./assistant/ask.ts";
import { judge } from "./assistant/own.ts";
import { ended, gap, heard } from "./assistant/press.ts";
import type { Assist } from "./assistant/useAssistant";
import type { Playing } from "./assistant/voice";
import { fill, mark, MISSING, placeKey, questions, type Wrote } from "./speech/open.ts";
import { wordList } from "./speech/prompt.ts";
import { tidy } from "./speech/tidy.ts";
import { loadWords, unknown } from "./speech/unknown.ts";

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

type Lost = { at: number; from: number; to: number };
type Piece = { audio: Float32Array; text: string | null; lost: Lost[]; said: number; limit: number; faint: number; seen?: boolean; own?: { text: string; until: number }; question?: "live" | "alone" };   // said = when it began; seen = a preview answers for it; own = what the assistant's voice said in it, up to which frame; question = asked by press, while dictating or not

export function useDictation(onCommit: (text: string) => void, assist?: Assist) {
  const [status, setStatus] = useState<"idle" | "loading" | "listening" | "error">("idle");
  const [progress, setProgress] = useState(0);
  const [fetching, setFetching] = useState(false);        // the speech model is being loaded, also after Stop: what was said waits for it
  const [partial, setPartial] = useState("");
  const [error, setError] = useState("");
  const worker = useRef<Worker | null>(null);
  const audio = useRef<{ ctx: AudioContext; stream: MediaStream; node: ScriptProcessorNode } | null>(null);
  const segment = useRef<Float32Array[]>([]);
  const loud = useRef<number[]>([]);                      // loudness of the growing segment ...
  const room = useRef<number[]>([]);                      // ... and of the last minute, to tell speech from the noise of the room
  const chart = useRef<string[]>([]), words = useRef("");
  const [clips, setClips] = useState<Record<string, Float32Array>>({});   // the sound of passages without words, by their mark; in memory only
  const [kept, setKept] = useState<Set<string>>(new Set());   // "leave as it is": open.ts placeKey
  const leave = useRef(kept); leave.current = kept;
  const [silent, setSilent] = useState(false), voice = useRef(false);   // no voice at all since Start: a muted or wrong microphone, or nobody has spoken yet
  const [noisy, setNoisy] = useState(false), still = useRef(0);   // a loud room in which no voice stands out: nothing is written, so the page says it
  const [wrote, setWrote] = useState<Wrote[]>([]);
  const [list, setList] = useState<Set<string> | null>(null), asked = useRef(false);   // all words there are (speech/unknown.ts), from the end of the first dictation on
  const unfinished = useRef(false);                       // the last piece did not end its sentence
  const shown = useRef("");                               // the grey text on the screen
  const look = useRef<{ id: number; end: number; ms: number; at: number; text?: string; doubt?: boolean } | null>(null);   // the last preview: up to which frame, and its answer
  const busy = useRef(false);
  const seq = useRef(0);
  const due = useRef(new Map<number, Piece>());   // committed segments in the order they were spoken; text null = none yet
  const [waiting, setWaiting] = useState(0);              // how many of them (for the page)
  const run = useRef(0);                                  // counts Start and Stop: a microphone that opens after Stop is closed again
  const watch = useRef<number | null>(null);
  const timer = useRef<number | null>(null);
  const ready = useRef(false);

  const [asking, setAsking] = useState<"" | "opening" | "hearing" | "reading">("");      // a question by press
  const press = useRef<{ at: number; frame: number; cut: boolean } | null>(null), alone = useRef(false), bounce = useRef(0);   // frame = where in the segment; cut = its piece has begun; alone = the microphone is on for this question only; bounce = the last press of all
  const helper = useRef(assist); helper.current = assist;  // a ref: the worker and the clock below live longer than one render
  const over = useRef<Playing | null>(null);              // the assistant's voice is (or was) in the growing segment
  const met = useRef<Playing | null>(null);               // the last one the dictation knows of: one answer is one piece
  const SETTLE = 500, CALM = 0.3, LONGEST = 25;           // ms after its last word, then a pause of so many seconds ends its piece, or so many seconds in all

  const see = (t: string) => { shown.current = t; setPartial(t); };
  // One finished piece goes into the dictation: its form tidied, names from this patient's chart and misheard eye words written, passages without words marked.
  const write = ({ audio: sound, text, lost, said: began, own, question, limit }: Piece) => {
    if (question && (question === "alone" || text?.trim() || !lost.length)) {      // what is left of it was said behind the question: dictated, and what was not heard there is marked like everywhere else
      const whole = text ?? "", at = lost.map((l) => Math.min(l.at, whole.length)), marks = lost; let put = "", o = 0; at.forEach((a, k) => { put += whole.slice(o, a) + ` ${gap(k)} `; o = a; });
      const rest = answered(put + whole.slice(o), question, lost.length > 0); text = ""; lost = [];
      for (const c of rest) { const k = c.charCodeAt(0) - 0xe000; if (k >= 0 && k < marks.length) lost.push({ ...marks[k], at: text.length }); else text += c; }
    } else if (question) { quit(); helper.current?.sorry("The question was not heard. Its sound is marked in your text."); }
    let words = text ?? "", mine = own == null; const sounds: Record<string, Float32Array> = {};   // mine: these are the doctor's words, and may be a question
    if (own != null) {   // somebody else's words in it are never guessed at: the physician hears the sound and decides
      const what = judge(own.text, words, lost.length > 0, levels(sound), room.current, own.until); if (what === "mute") helper.current?.echoed(); if (what === "drop" || (what === "keep" && !lost.length && helper.current?.hushed(words))) return;
      if (what === "write") mine = true; else { words = ""; lost = [{ at: 0, from: 0, to: sound.length / RATE }]; }
    }
    let out = "", from = 0;
    for (const l of lost) {
      const m = mark(began + l.from * 1000);
      out += words.slice(from, l.at) + ` ${m} `; from = l.at; sounds[MISSING.exec(m)![1]] = sound.slice(Math.max(0, Math.floor((l.from - 0.7) * RATE)), Math.ceil((l.to + 0.7) * RATE));
    }
    out = (out + words.slice(from)).replace(/ +/g, " ").replace(/ ,/g, ",").trim();
    // who asks waits for the answer: when somebody has gone on speaking, it was dictated. Aloud only if it ended just now.
    const since = due.current.size ? Infinity : spoken(loud.current, faintLevel(room.current));
    if (out && helper.current?.on() && mine) out = helper.current!.take(out, since < 0.2, !!audio.current && since < 0.06 && Date.now() - began - (sound.length / RATE) * 1000 < 6000, began + (Math.max(0, levels(sound).findIndex((x) => x > limit)) / FPS) * 1000);      // when the first word was said: a piece begins with up to two seconds of silence
    if (!out) return;
    const named = fill(tidy(out, unfinished.current), chart.current, leave.current);
    unfinished.current = !/[.;?!]$/.test(out);
    if (named.wrote.length) setWrote((w) => [...w, ...named.wrote]);
    if (Object.keys(sounds).length) setClips((c) => ({ ...c, ...sounds }));
    onCommit(named.text);
  };
  const quit = () => setAsking((a) => (a === "reading" && ![...due.current.values()].some((p) => p.question) ? "" : a));      // another question may still be read
  const answered = (words: string, how: "live" | "alone", part: boolean) => { quit(); return helper.current ? helper.current.heard(words, how === "live", part) : heard(words, how === "live").rest; };
  const owed = () => [...due.current.values()].filter((p) => p.question !== "alone").length;            // pieces without their words that may hold dictated ones: also a question asked while dictating
  const settle = () => {
    for (const [id, p] of due.current) {   // in the order they were spoken
      if (p.text === null) break;
      due.current.delete(id); write(p);
    }
    setWaiting(owed()); alarm(); see("");
  };

  // The clock runs while words are due, and only a sign of life from the worker (`again`) starts it anew: who keeps speaking must not hide that nobody writes.
  const alarm = (again = false) => {
    if (watch.current && (again || !due.current.size)) { clearTimeout(watch.current); watch.current = null; }
    if (!watch.current && due.current.size) watch.current = window.setTimeout(() => fail("the speech engine does not answer"), NO_ANSWER_MS);
  };
  // The speech engine is gone: stop listening and say so. Every piece it owes gets a mark with its sound; what was already on the screen is kept. The box still takes typing.
  const fail = (why: string) => {
    const limit = speechLevel(room.current), faint = faintLevel(room.current), rest = flatten(), grey = shown.current;
    const all = [...due.current.values()]; if (!nobody(levels(rest), limit, faint)) all.push({ audio: rest, text: null, lost: [], limit, faint, said: Date.now() - (rest.length / RATE) * 1000, question: press.current?.cut ? (alone.current ? "alone" : "live") : undefined });
    press.current = null; alone.current = false;
    const first = all.find((p) => p.text === null);   // the grey words belong to the oldest piece without an answer
    all.forEach((p) => { if (p.text === null) { p.text = p === first ? grey : ""; p.lost = [{ at: p.text.length, from: 0, to: p.audio.length / RATE }]; } write(p); });
    const lost = all.some((p) => p.question !== "alone"); setAsking("");
    run.current++; busy.current = false; ready.current = false; segment.current = [];
    stopAudio(); learn();
    worker.current?.terminate(); worker.current = null; setFetching(false);
    due.current.clear(); setWaiting(0); alarm(); see(""); look.current = null; loud.current = []; over.current = null; helper.current?.hush();
    setError(why + (lost ? ". Your last words are missing: see below" : "")); setStatus("error");
  };

  const getWorker = useCallback(() => {
    if (!worker.current) {
      setProgress(0); setFetching(true);
      worker.current = new Worker(new URL("./whisper.worker.ts", import.meta.url), { type: "module" });
      worker.current.onmessage = (e) => {
        const m = e.data;
        alarm(true);
        if (m.type === "error") {
          fail(/fetch|network|load/i.test(m.message) ? "the speech model could not be loaded (check the connection to the server)" : m.message);
        }
        if (m.type === "loading") setProgress(Math.round(m.progress ?? 0));
        if (m.type === "ready") {
          ready.current = true; setFetching(false);
          setStatus((s) => (s === "loading" ? "listening" : s));
        }
        if (m.type === "text") {
          busy.current = false;
          const p = due.current.get(m.id), l = look.current;
          if (l && l.id === m.id) { l.ms = performance.now() - l.at; l.text = m.text; l.doubt = m.doubt; }
          if (p?.seen && m.doubt) { p.seen = false; ask(m.id, p.audio, p.limit, p.faint, true); if (!p.question && helper.current?.on() && endsAsking(m.text)) helper.current.early(m.text); }   // the preview missed something: listen again, properly
          else if (p) { p.text = m.text; p.lost = m.lost ?? []; settle(); }
          else if (!due.current.size && l?.id === m.id && !press.current) see(m.text);      // a question is no dictated text, not even in grey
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

  const ask = (id: number, samples: Float32Array, limit: number, faint: number, final: boolean) => {
    busy.current = true; const audio = samples.slice();   // a copy: the sound is kept until its words are there
    worker.current!.postMessage({ id, audio, prompt: words.current, limit, faint, final }, [audio.buffer]);
  };
  // Hears the growing segment again (a preview), or commits its first `frames` (all of it by default).
  const send = (commit: boolean, frames = Infinity) => {
    const all = flatten(), limit = speechLevel(room.current), faint = faintLevel(room.current), l = look.current, lv = loud.current;
    if (!commit) {   // only when the engine has nothing else to do, and not so often that the last words would have to wait for it. It ends in a pause, so that the piece can be cut there and this answer kept.
      // With the assistant on, somebody may be waiting for an answer: it listens as soon as the speaker pauses, and not in the middle of speech, when that would only make the question wait.
      const waits = helper.current?.on() && lv.length < 12 * FPS, hush = waits && spoken(lv, faint, Math.floor(lv.length - 0.35 * FPS)) === 0;
      if (busy.current || !ready.current || (waits ? !hush : l && performance.now() - l.at < 1.5 * l.ms)) return;
      const heard = l?.end ?? 0; frames = lastPause(lv, faint);
      if (spoken(lv, limit, heard, frames) < 0.3) { if (spoken(lv, limit, heard) < (heard ? 5 : 1.5)) return; frames = lv.length; }   // no pause for a while: up to now
    }
    const cut = Math.min(all.length, frames * FRAME), end = Math.min(lv.length, frames);
    const samples = all.slice(0, cut), id = ++seq.current;
    if (commit) {
      const question = press.current?.cut ? (alone.current ? "alone" as const : "live" as const) : undefined;
      const rest = all.slice(cut), v = over.current, own = v && !question ? { text: v.text, until: Math.max(0, Math.min(end, lv.length - Math.floor(((Date.now() - v.until) / 1000) * FPS) + 2)) } : undefined; over.current = null;
      segment.current = rest.length ? [rest] : []; loud.current = levels(rest); look.current = null;
      if (question) { press.current = null; setAsking("reading"); if (alone.current) { alone.current = false; stopAudio(); } }
      // silence is not sent: the model invents words for it. A last short word is speech.
      if (nobody(levels(samples), limit, faint) && !(samples.length < RATE / 2 && samples.some((x) => Math.abs(x) > 0.02))) { if (question) answered("", question, false); if (!due.current.size) see(""); return; }
      const p: Piece = { audio: samples, text: null, lost: [], limit, faint, said: Date.now() - (all.length / RATE) * 1000, own, question };
      if (l && l.end <= end && spoken(lv, faint, l.end, end) < 0.06) {   // a preview has already heard every word of it (or is about to): no second pass, no second wait
        p.seen = l.text == null;
        if (p.seen) { due.current.set(l.id, p); setWaiting(owed()); alarm(); return; }
        if (!l.doubt) { p.text = l.text ?? ""; due.current.set(l.id, p); settle(); return; }
      }
      due.current.set(id, p); setWaiting(owed()); alarm();
    } else look.current = { id, end, ms: 0, at: performance.now() };
    ask(id, samples, limit, faint, commit);
  };

  const hearing = (x: Float32Array, from: number) => {
    const s = resample(x, from); segment.current.push(s);
    const have = segment.current.reduce((n, p) => n + p.length, 0), done = loud.current.length * FRAME;
    if (have - done < FRAME) return;
    const fresh = levels(tail(have - done)); loud.current.push(...fresh); if (!talking()) room.current.push(...fresh); if (room.current.length > 60 * FPS) room.current.splice(0, room.current.length - 60 * FPS);
    if (press.current && !press.current.cut) part();
  };
  // What was said before the press is dictated, to the end of its last word. When it was quiet before the press, or the first word of the question had just begun behind a pause, everything from there on is the question: people press and speak at the same moment.
  const part = () => {
    const lv = loud.current, faint = faintLevel(room.current), at = Math.min(press.current!.frame, lv.length);
    let on = at; for (let i = at - 1; i >= 0 && on - i <= 0.12 * FPS; i--) if (lv[i] > faint) on = i;      // where the word began that was being said at the press ...
    let calm = 0; while (calm < on && lv[on - 1 - calm] <= faint) calm++;                                  // ... and how long it was quiet before that
    const begins = at - on <= 0.5 * FPS && (calm === on || calm >= (on === at ? 0.12 : 0.25) * FPS), pause = pauseAt(lv, faint, lv.length - 1) >= 0.12;
    if (!begins && !pause && Date.now() - press.current!.at < 800) return;
    talking(); const end = begins ? Math.max(0, on - 5) : pause ? Infinity : quietest(lv, at, lv.length); if (end > 0) send(true, end); if (press.current) press.current.cut = true;
  };
  // Its voice has begun: from here on the segment belongs to it, with everything since the last cut (nobody had spoken in that, else it would not have begun).
  const talking = () => {
    const p = helper.current?.playing();
    if (p && p !== met.current) { met.current = p; over.current = { ...p, text: over.current ? `${over.current.text} ${p.text}` : p.text }; look.current = null; }
    if (p && over.current) over.current.until = p.until;      // it may have been stopped early
    return !!over.current;
  };
  // Its piece ends at the first pause after its last word, so that what the doctor says next is heard as usual.
  const after = () => {
    const lv = loud.current, faint = faintLevel(room.current), since = Date.now() - (met.current?.until ?? 0) - SETTLE;
    if (since < 0) return;
    let quiet = 0;
    for (let i = Math.max(0, lv.length - Math.floor((since / 1000 + CALM) * FPS)); i < lv.length; i++) { quiet = lv[i] <= faint ? quiet + 1 : 0; if (quiet >= CALM * FPS) return send(true, i - Math.floor((CALM * FPS) / 2)); }
    if (lv.length >= LONGEST * FPS) send(true, quietest(lv, lv.length - 3 * FPS, lv.length));
  };
  const tail = (n: number) => {   // the last n samples
    const out = new Float32Array(n);
    for (let i = segment.current.length - 1, left = n; i >= 0 && left > 0; i--) { const p = segment.current[i], k = Math.min(left, p.length); out.set(p.subarray(p.length - k), left - k); left -= k; }
    return out;
  };
  const tick = () => {
    if (press.current) { const lv = loud.current; if (press.current.cut) { const end = ended(lv, faintLevel(room.current)); send(end, end && lv.length >= LONGEST * FPS ? quietest(lv, lv.length - 3 * FPS, lv.length) : undefined); } return; }      // it is read at the first short pause already, and answered when nothing follows
    if (talking()) return after();
    const lv = loud.current, limit = speechLevel(room.current), faint = faintLevel(room.current), l = look.current;
    // a question, or an answer to one of the note's, and then silence: taken now, not at the next pause of a second
    const calm = l?.text && helper.current?.on() && spoken(lv, faint, l.end) < 0.06 ? pauseAt(lv, faint, l.end) : 0;
    if (l?.text && ((calm >= 0.6 && endsAsking(l.text)) || (calm >= 0.9 && helper.current?.awaits(l.text)))) { send(true, l.end); if (l.doubt) helper.current?.early(l.text); return; }   // the words are heard again, the doctor does not wait for that
    if (lv.length > 2 * FPS && nobody(lv, limit, faint, 0.25)) {   // nobody has spoken yet: keep only the last second
      const all = flatten(), keep = all.slice((lv.length - FPS) * FRAME); segment.current = [keep]; loud.current = levels(keep); look.current = null;
      const last = room.current.slice(-5 * FPS).sort((a, b) => a - b); still.current += lv.length / FPS - 1; const loudRoom = last[last.length >> 1] > 0.012; setNoisy(still.current > 8 && loudRoom); setSilent(still.current > 8 && !loudRoom && !voice.current); return;
    }
    if (spoken(lv, limit) >= 0.3) { still.current = 0; voice.current = true; setNoisy(false); setSilent(false); }
    const cut = cutNow(lv, limit, faint), at = look.current?.end ?? 0;
    if (cut) send(true, at >= 7 * FPS && pauseAt(lv, faint, at) >= 0.2 ? at : cut);   // rather at the pause up to which the words are already there
    else send(false);
  };

  const start = useCallback(async (question = false) => {
    const mine = ++run.current;
    if (!question && alone.current) {                     // the microphone was opened for a question: that one ends here, and the dictation begins
      alone.current = false;
      if (audio.current && press.current) { send(true); setStatus(ready.current ? "listening" : "loading"); return; }
      press.current = null; setAsking("");
    }
    try {
      getWorker();
      if (!question) setStatus(ready.current ? "listening" : "loading"); // audio is kept while the model loads
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } });
      if (mine !== run.current) { stream.getTracks().forEach((t) => t.stop()); return; }   // Stop was pressed (or it failed) while the browser was asking
      // An answer that had ended before the microphone opened is not in the recording. Counted as if it were, the first sentence came back as "words missing", not as words.
      over.current = null; const last = helper.current?.playing() ?? null; met.current = last && (question || last.until + SETTLE <= Date.now()) ? last : null;      // and one that this press has stopped
      const ctx = new AudioContext(); // the device's own rate; resampled to 16 kHz below
      const node = ctx.createScriptProcessor(4096, 1, 1);
      node.onaudioprocess = (e) => hearing(e.inputBuffer.getChannelData(0), ctx.sampleRate);
      ctx.createMediaStreamSource(stream).connect(node);
      node.connect(ctx.destination);
      audio.current = { ctx, stream, node };
      segment.current = []; loud.current = []; look.current = null;
      if (question) { press.current = { at: Date.now(), frame: 0, cut: true }; setAsking("hearing"); }
      timer.current = window.setInterval(tick, 300);
    } catch (err: any) {
      if (mine !== run.current) return;
      const why = err?.name === "NotAllowedError" ? "microphone permission was denied" : "microphone not available";
      if (question) { alone.current = false; press.current = null; setAsking(""); helper.current?.sorry(`Not asked: ${why}. Type the question instead.`); return; }
      setError(why); setStatus("error"); press.current = null; setAsking("");
    }
  }, [getWorker]);

  // Only when the microphone is off: reading the list takes a tablet a third of a second, and sound would be lost. Without it nothing is named, and dictation goes on.
  function learn() { if (!asked.current) { asked.current = true; loadWords().then(setList, () => { asked.current = false; }); } }
  function stopAudio() {
    still.current = 0; voice.current = false; setNoisy(false); setSilent(false);
    if (timer.current) clearInterval(timer.current);
    timer.current = null;
    audio.current?.node.disconnect();
    audio.current?.stream.getTracks().forEach((t) => t.stop());
    audio.current?.ctx.close();
    audio.current = null;
  }

  const stop = useCallback(() => {
    run.current++;
    talking(); helper.current?.hush();   // a voice that has begun since the last tick is in the rest, too
    stopAudio();
    if (worker.current) { send(true); learn(); }
    press.current = null; setAsking((a) => (a === "reading" ? a : ""));
    setStatus((s) => (s === "error" ? s : "idle"));
  }, []);

  /** "Ask by voice". Pressed again: the question is said, no need to wait for the pause. */
  const question = () => {
    const again = Date.now() - bounce.current < 400; bounce.current = Date.now(); if (again) return;      // a foot pedal bounces
    if (press.current) { if (press.current.cut) send(true); return; }
    if (!assist || alone.current) return;
    assist.begin(); assist.hush();
    if (status === "listening" || status === "loading") { press.current = { at: Date.now(), frame: loud.current.length, cut: !audio.current }; setAsking("hearing"); return; }
    alone.current = true; setAsking("opening"); setStatus("idle"); setError(""); void start(true);
  };
  /** Never mind: while dictating what was said since the press is dictated like everything else, otherwise it is forgotten. */
  const unask = () => {
    if (!press.current && !alone.current) return false;
    if (!alone.current && press.current?.cut && spoken(loud.current, faintLevel(room.current)) > 0.2) helper.current?.sorry("What you said since the press is dictated: it comes into your text.");
    if (alone.current) { run.current++; stopAudio(); segment.current = []; loud.current = []; }
    press.current = null; bounce.current = 0; alone.current = false; setAsking([...due.current.values()].some((p) => p.question) ? "reading" : ""); return true;
  };
  useEffect(() => { if (!assist) unask(); }, [!assist]);   // eslint-disable-line react-hooks/exhaustive-deps
  if (assist) assist.free.current = () => !!audio.current && !press.current && spoken(loud.current, faintLevel(room.current)) < 0.06;
  useEffect(() => () => { run.current++; stopAudio(); if (watch.current) clearTimeout(watch.current); worker.current?.terminate(); }, []);
  const pending = status === "listening" || status === "loading" || waiting > 0;
  /** The names on this patient's chart: expected by the model, and the only ones written without asking. */
  const tell = useCallback((names: string[]) => { chart.current = names; words.current = wordList(names); }, []);
  /** What still needs a decision in `text` from the place `from` on, before a note is made of it. */
  const asks = (text: string, from = 0) => questions(text, chart.current, kept).filter((q) => q.end > from);
  /** Words of `text` that are no words. Not those a question is or was about, nor what was put back on purpose. */
  const strange = (text: string) => { if (!list) return []; const found = unknown(text, list), open = found.length ? questions(text, chart.current, new Set()) : []; return found.filter((u) => !open.some((q) => q.start < u.start + u.word.length && u.start < q.end) && !kept.has(placeKey(text, u.start, u.start + u.word.length))); };
  const keep = (place: string, undone?: Wrote) => { setKept((k) => new Set(k).add(place)); if (undone) setWrote((w) => w.filter((x) => x !== undone)); };
  return { status, progress, fetching, partial, error, noisy, silent, pending, clips, wrote, tell, asks, strange, keep, asking, question, unask, start: () => (setError(""), helper.current?.begin(), start()), stop };
}
