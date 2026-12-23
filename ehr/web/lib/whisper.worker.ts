// Speech-to-text that runs entirely in the browser (WebAssembly); audio never leaves the device. The model and the engine come from this app itself
// (public/speech/, put there by speech_files.mjs); only the public demo takes them from their public home.
// In: { id, audio?, prompt?, limit?, faint?, final? }. Out: loading / ready / busy (still at it) / text { id, text, lost, doubt } / error. `lost` = speech that got no words (lib/speech/hear.ts).
import * as lib from "@huggingface/transformers";
import { RATE, levels, speechLevel } from "./speech/cut";
import { load } from "./speech/engine";
import { hear, type Decode } from "./speech/hear";

if (process.env.NEXT_PUBLIC_DEMO !== "1") {
  const home = new URL("/speech/", self.location.origin).href, wasm = lib.env.backends.onnx.wasm!;
  lib.env.allowRemoteModels = false; lib.env.allowLocalModels = true; lib.env.localModelPath = "/speech/";   // a path, not an address: the library takes only a path for local files
  wasm.wasmPaths = { mjs: home + "ort-wasm-simd-threaded.mjs", wasm: home + "ort-wasm-simd-threaded.wasm" };
}
if (self.crossOriginIsolated) lib.env.backends.onnx.wasm!.numThreads = Math.max(1, Math.min(6, (navigator.hardwareConcurrency || 2) - 1));

let model: Promise<Decode> | null = null;
const getModel = () => model ??= load(lib, { device: "wasm", progress_callback: (p: any) => { if (p.status === "progress") self.postMessage({ type: "loading", progress: p.progress }); } })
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
