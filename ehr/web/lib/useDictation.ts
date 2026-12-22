"use client";
// Live dictation: microphone -> 16 kHz samples -> in-browser Whisper (worker).
// Whisper is not a streaming model, so the current segment is re-transcribed every
// ~1 s while it grows (shown as grey "partial" text) and committed after ~12 s or on Stop.
// `pending` = words may still arrive: the microphone is on (or being opened, or the model is loading), or a committed segment has no text yet.
// Whoever signs, makes the note or leaves must wait for it: the last words come AFTER Stop.
import { useCallback, useEffect, useRef, useState } from "react";

const RATE = 16000;
const SEGMENT_SECONDS = 12;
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

export function useDictation(onCommit: (text: string) => void) {
  const [status, setStatus] = useState<"idle" | "loading" | "listening" | "error">("idle");
  const [progress, setProgress] = useState(0);
  const [partial, setPartial] = useState("");
  const [error, setError] = useState("");
  const worker = useRef<Worker | null>(null);
  const audio = useRef<{ ctx: AudioContext; stream: MediaStream; node: ScriptProcessorNode } | null>(null);
  const segment = useRef<Float32Array[]>([]);
  const busy = useRef(false);
  const seq = useRef(0);
  const due = useRef(new Map<number, string | null>());   // committed segments in the order they were spoken; null = no text yet
  const [waiting, setWaiting] = useState(0);              // how many of them (for the page)
  const run = useRef(0);                                  // counts Start and Stop: a microphone that opens after Stop is closed again
  const watch = useRef<number | null>(null);
  const timer = useRef<number | null>(null);
  const ready = useRef(false);

  // Every sign of life from the worker starts the clock again; it only runs while words are due.
  const alarm = () => { if (watch.current) clearTimeout(watch.current); watch.current = due.current.size ? window.setTimeout(() => fail("the speech engine does not answer"), NO_ANSWER_MS) : null; };
  // The speech engine is gone: stop listening and say so, also that words are missing when they are. The box still takes typing.
  const fail = (why: string) => {
    const lost = due.current.size > 0 || segment.current.length > 0;
    run.current++; busy.current = false; ready.current = false; segment.current = [];
    stopAudio();
    worker.current?.terminate(); worker.current = null;
    due.current.clear(); setWaiting(0); alarm(); setPartial("");
    setError(why + (lost ? ". Your last words may be missing" : "")); setStatus("error");
  };

  const getWorker = useCallback(() => {
    if (!worker.current) {
      worker.current = new Worker(new URL("./whisper.worker.ts", import.meta.url), { type: "module" });
      worker.current.onmessage = (e) => {
        const m = e.data;
        alarm();
        if (m.type === "error") {
          fail(/fetch|network|load/i.test(m.message)
            ? "could not download the speech model (check the internet connection; some school or work networks block huggingface.co)"
            : m.message);
        }
        if (m.type === "loading") setProgress(Math.round(m.progress ?? 0));
        if (m.type === "ready") {
          ready.current = true;
          setStatus((s) => (s === "loading" ? "listening" : s));
        }
        if (m.type === "text") {
          busy.current = false;
          if (due.current.has(m.id)) {
            due.current.set(m.id, m.text);
            for (const [id, text] of due.current) {   // in the order they were spoken
              if (text === null) break;
              due.current.delete(id);
              if (text) onCommit(text);
            }
            setWaiting(due.current.size); alarm(); setPartial("");
          } else if (!due.current.size) setPartial(m.text);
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

  const send = (commit: boolean) => {
    let samples = flatten();
    if (samples.length < RATE / 2) {   // too short to be heard as speech; a last word is lengthened with silence, but silence alone is not sent (the model invents words for it)
      if (!commit || !samples.some((x) => Math.abs(x) > 0.02)) return;
      const long = new Float32Array(RATE / 2); long.set(samples); samples = long;
    }
    const id = ++seq.current;
    if (commit) {
      due.current.set(id, null); setWaiting(due.current.size); alarm();
      segment.current = [];
    } else if (busy.current) return; // skip a partial while the worker is still busy
    busy.current = true;
    worker.current!.postMessage({ id, audio: samples }, [samples.buffer]);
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
      node.onaudioprocess = (e) => segment.current.push(resample(e.inputBuffer.getChannelData(0), ctx.sampleRate));
      ctx.createMediaStreamSource(stream).connect(node);
      node.connect(ctx.destination);
      audio.current = { ctx, stream, node };
      segment.current = [];
      timer.current = window.setInterval(() => {
        const secs = segment.current.reduce((n, p) => n + p.length, 0) / RATE;
        send(secs >= SEGMENT_SECONDS);
      }, 1000);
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
  return { status, progress, partial, error, pending, start: () => (setError(""), start()), stop };
}
