// Speech-to-text that runs entirely in the browser (WebAssembly); audio never leaves the device. The model and the engine come from this app itself
// (public/speech/, put there by speech_files.mjs), in the public demo as well.
// In: { id, audio?, prompt?, limit?, faint?, final? }. Out: loading { progress: percent } / ready / busy (still at it) / text { id, text, lost, doubt } / error. `lost` = speech that got no words (lib/speech/hear.ts).
import * as lib from "@huggingface/transformers";
import { RATE, levels, speechLevel } from "./speech/cut";
import { BYTES, load } from "./speech/engine";
import { hear, type Decode } from "./speech/hear";

const path = (process.env.NEXT_PUBLIC_BASE_PATH ?? "") + "/speech/", home = new URL(path, self.location.origin).href, wasm = lib.env.backends.onnx.wasm!;
lib.env.allowRemoteModels = false; lib.env.allowLocalModels = true; lib.env.localModelPath = path;   // a path, not an address: the library takes only a path for local files
wasm.wasmPaths = { mjs: home + "ort-wasm-simd-threaded.mjs", wasm: home + "ort-wasm-simd-threaded.wasm" };
if (self.crossOriginIsolated) wasm.numThreads = Math.max(1, Math.min(6, (navigator.hardwareConcurrency || 2) - 1));

let model: Promise<Decode> | null = null;
// One number for all files together, counted here as they arrive. Asked for its own numbers, the library gives one per file (100, 0, 43, 100, ...) and first
// fetches every big file only to learn its size: twice the wait.
let have = 0;
lib.env.fetch = async (url: any, init?: any) => {
  const r = await fetch(url, init); if (!r.body) return r;
  const count = new TransformStream<Uint8Array, Uint8Array>({ transform(part, out) { have += part.length; self.postMessage({ type: "loading", progress: Math.min(99, (100 * have) / BYTES) }); out.enqueue(part); } });
  return new Response(r.body.pipeThrough(count), { status: r.status, statusText: r.statusText, headers: r.headers });
};
const getModel = () => model ??= load(lib, { device: "wasm" })
  .then((m) => { self.postMessage({ type: "ready", device: "wasm" }); return m; }, (e) => { model = null; throw new Error(`could not load the speech model: ${e?.message ?? e}`); });

type Ask = { id: number; audio?: Float32Array; prompt?: string; limit?: number; faint?: number; final?: boolean };
self.onmessage = async ({ data }: MessageEvent<Ask>) => {
  try {
    const engine = await getModel(), decode: Decode = async (a, p) => { const r = await engine(a, p); self.postMessage({ type: "busy" }); return r; };
    if (!data.audio) return; // warm-up message
    let audio = data.audio;
    if (audio.length < RATE / 2) { audio = new Float32Array(RATE / 2); audio.set(data.audio); }   // one short word: lengthened with silence
    const { text, lost, doubt } = await hear(decode, audio, data.prompt ?? "", data.limit ?? speechLevel(levels(audio)), data.final !== false, data.faint);
    self.postMessage({ type: "text", id: data.id, text, lost, doubt });
  } catch (err: any) { self.postMessage({ type: "error", message: String(err?.message ?? err) }); }
};
