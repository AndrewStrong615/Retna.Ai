"use client";
// Live dictation: microphone -> 16 kHz samples -> in-browser Whisper (worker).
// Whisper is not a streaming model, so the current segment is re-transcribed every
// ~1 s while it grows (shown as grey "partial" text) and committed after ~12 s or on Stop.
import { useCallback, useEffect, useRef, useState } from "react";

const RATE = 16000;
const SEGMENT_SECONDS = 12;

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
  const commitId = useRef<number | null>(null);
  const timer = useRef<number | null>(null);
  const ready = useRef(false);

  const getWorker = useCallback(() => {
    if (!worker.current) {
      worker.current = new Worker(new URL("./whisper.worker.ts", import.meta.url), { type: "module" });
      worker.current.onmessage = (e) => {
        const m = e.data;
        if (m.type === "error") {
          // Model download or speech engine failed: stop listening and say why (the box still takes typing).
          busy.current = false;
          stopAudio();
          worker.current?.terminate();
          worker.current = null;
          ready.current = false;
          setError(/fetch|network|load/i.test(m.message)
            ? "could not download the speech model (check the internet connection; some school or work networks block huggingface.co)"
            : m.message);
          setStatus("error");
        }
        if (m.type === "loading") setProgress(Math.round(m.progress ?? 0));
        if (m.type === "ready") {
          ready.current = true;
          setStatus((s) => (s === "loading" ? "listening" : s));
        }
        if (m.type === "text") {
          busy.current = false;
          if (m.id === commitId.current) {
            commitId.current = null;
            setPartial("");
            if (m.text) onCommit(m.text);
          } else if (commitId.current === null) setPartial(m.text);
        }
      };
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
    const samples = flatten();
    if (samples.length < RATE / 2) return;
    const id = ++seq.current;
    if (commit) {
      commitId.current = id;
      segment.current = [];
    } else if (busy.current) return; // skip a partial while the worker is still busy
    busy.current = true;
    worker.current!.postMessage({ id, audio: samples }, [samples.buffer]);
  };

  const start = useCallback(async () => {
    try {
      getWorker();
      setStatus(ready.current ? "listening" : "loading"); // audio is kept while the model loads
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } });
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
      setError(err?.name === "NotAllowedError" ? "Microphone permission was denied." : "Microphone not available.");
      setStatus("error");
    }
  }, [getWorker]);

  function stopAudio() {
    if (timer.current) clearInterval(timer.current);
    audio.current?.node.disconnect();
    audio.current?.stream.getTracks().forEach((t) => t.stop());
    audio.current?.ctx.close();
    audio.current = null;
  }

  const stop = useCallback(() => {
    stopAudio();
    if (worker.current) send(true);
    setStatus("idle");
  }, []);

  useEffect(() => () => worker.current?.terminate(), []);
  return { status, progress, partial, error, start: () => (setError(""), start()), stop };
}
