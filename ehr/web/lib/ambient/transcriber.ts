// Local speech-to-text for ambient capture: microphone -> 16 kHz -> the existing in-browser Whisper worker
// (lib/whisper.worker.ts; audio never leaves the device). Unlike lib/useDictation.ts (one text blob), it emits ORDERED,
// VERSIONED transcript segments in the ambient contract's shape:
//   - every chunk of speech has a stable id (`<prefix>-<n>`), `seq` = n, `start_ms` / `end_ms` = its place in the recording;
//   - while a chunk grows it is re-transcribed about once a second and sent as `final: false` with a rising `revision`;
//   - when it is committed (about 12 s, or on pause / stop) the same id is sent `final: true` with the next revision.
// The server never lets a provisional text replace a final one and refuses an older revision, so a late or repeated send is
// harmless. Whisper is not a streaming model and does not know who spoke: `speaker` comes from the screen's label.
import type { Segment, Speaker } from "./contract";

export interface Transcriber {
  // Begin with an already-open microphone stream. `emit` gets every segment version; `fail` a transcription failure.
  start(stream: MediaStream, emit: (s: Segment) => void, fail: (message: string) => void, offsetMs?: number): Promise<void>;
  // offsetMs: where this transcriber starts in the session's recording (a resumed session continues after the earlier speech)
  // Commit the current chunk (its final version is emitted before this resolves) and stop taking audio.
  flush(): Promise<void>;
  resume(stream: MediaStream): void;
  close(): void;
  progress?: () => number;   // model download, 0-100
}

const RATE = 16000, CHUNK_S = 12;
function resample(x: Float32Array, from: number): Float32Array {
  if (from === RATE) return new Float32Array(x);
  const out = new Float32Array(Math.floor((x.length * RATE) / from));
  for (let i = 0; i < out.length; i++) { const p = (i * from) / RATE, j = Math.floor(p), f = p - j; out[i] = x[j] * (1 - f) + (x[j + 1] ?? x[j]) * f; }
  return out;
}

export class WhisperTranscriber implements Transcriber {
  private worker: Worker | null = null;
  private audio: { ctx: AudioContext; node: ScriptProcessorNode; stream: MediaStream } | null = null;
  private chunk: Float32Array[] = []; private chunkStart = 0; private total = 0;   // samples
  private n = 0; private rev = 0; private msg = 0;
  private waiting = new Map<number, (t: string | null) => void>();
  private busy = false; private timer: number | null = null; private loaded = 0;
  private emit: (s: Segment) => void = () => {}; private fail: (m: string) => void = () => {}; private offset = 0;
  constructor(private prefix: string, private speaker: () => Speaker) {}
  progress = () => this.loaded;

  private ensureWorker() {
    if (this.worker) return;
    this.worker = new Worker(new URL("../whisper.worker.ts", import.meta.url), { type: "module" });
    this.worker.onmessage = (e) => {
      const m = e.data;
      if (m.type === "loading") this.loaded = Math.round(m.progress ?? 0);
      if (m.type === "text") { this.busy = false; this.waiting.get(m.id)?.(m.text); this.waiting.delete(m.id); }
      if (m.type === "error") {
        this.busy = false; for (const r of this.waiting.values()) r(null); this.waiting.clear();
        this.worker?.terminate(); this.worker = null;
        this.fail(/fetch|network|load/i.test(m.message) ? "The speech model could not be downloaded." : "Speech recognition failed on this device.");
      }
    };
    this.worker.postMessage({ id: 0 });   // start loading the model
  }
  private recognise(samples: Float32Array): Promise<string | null> {
    const id = ++this.msg; this.busy = true;
    return new Promise((res) => { this.waiting.set(id, res); this.worker!.postMessage({ id, audio: samples }, [samples.buffer]); });
  }
  private flat() { const out = new Float32Array(this.chunk.reduce((a, p) => a + p.length, 0)); let o = 0; for (const p of this.chunk) { out.set(p, o); o += p.length; } return out; }
  private seg(n: number, rev: number, text: string, final: boolean, startSamples: number, endSamples: number): Segment {
    return { id: `${this.prefix}-${n}`, speaker: this.speaker(), text, start_ms: this.offset + Math.round((startSamples / RATE) * 1000), end_ms: this.offset + Math.round((endSamples / RATE) * 1000), final, revision: rev, seq: n };
  }
  private async tick(commit: boolean) {
    const samples = this.flat(), start = this.chunkStart, end = start + samples.length, n = this.n;
    if (!commit) {   // a provisional version of the growing chunk (skipped while the worker is busy)
      if (samples.length < RATE / 2 || this.busy) return;
      const t = await this.recognise(samples);
      if (t && n === this.n) this.emit(this.seg(n, ++this.rev, t, false, start, end));
      return;
    }
    // commit: the next chunk starts now; this one gets its final version under the same id with the next revision
    this.chunk = []; this.chunkStart = this.total; this.n++; const rev = ++this.rev; this.rev = 0;
    if (samples.length < RATE / 2) return;
    const t = await this.recognise(samples);
    if (t) this.emit(this.seg(n, rev, t, true, start, end));
  }
  private attach(stream: MediaStream) {
    const ctx = new AudioContext(), node = ctx.createScriptProcessor(4096, 1, 1);
    node.onaudioprocess = (e) => { const s = resample(e.inputBuffer.getChannelData(0), ctx.sampleRate); this.chunk.push(s); this.total += s.length; };
    ctx.createMediaStreamSource(stream).connect(node); node.connect(ctx.destination);
    this.audio = { ctx, node, stream };
    this.timer = window.setInterval(() => { const secs = this.chunk.reduce((a, p) => a + p.length, 0) / RATE; void this.tick(secs >= CHUNK_S); }, 1000);
  }
  private detach() {
    if (this.timer) clearInterval(this.timer); this.timer = null;
    this.audio?.node.disconnect(); this.audio?.stream.getTracks().forEach((t) => t.stop()); void this.audio?.ctx.close(); this.audio = null;
  }
  async start(stream: MediaStream, emit: (s: Segment) => void, fail: (m: string) => void, offsetMs = 0) { this.emit = emit; this.fail = fail; this.offset = offsetMs; this.ensureWorker(); this.attach(stream); }
  async flush() { this.detach(); if (this.worker) await this.tick(true); }
  resume(stream: MediaStream) { this.ensureWorker(); this.chunkStart = this.total; this.attach(stream); }
  close() { this.detach(); this.worker?.terminate(); this.worker = null; }
}
