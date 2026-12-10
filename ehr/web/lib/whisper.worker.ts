// Speech-to-text that runs entirely in the browser (WebGPU if it works, else WebAssembly).
// The model files download once from the Hugging Face hub and are then served from the
// browser cache; audio never leaves the device. Self-host the model files (env.localModelPath)
// to drop even that first download.
import { pipeline, type AutomaticSpeechRecognitionPipeline } from "@huggingface/transformers";

const MODEL = "onnx-community/whisper-base.en";
let asr: Promise<AutomaticSpeechRecognitionPipeline> | null = null;

const make = (device: "webgpu" | "wasm") =>
  pipeline("automatic-speech-recognition", MODEL, {
    device,
    dtype: device === "webgpu" ? "fp32" : "q8",
    progress_callback: (p: any) => {
      if (p.status === "progress") self.postMessage({ type: "loading", progress: p.progress });
    },
  }) as Promise<AutomaticSpeechRecognitionPipeline>;

async function pick() {
  // navigator.gpu can exist while no GPU adapter is available (common on Windows laptops and
  // in some browsers), so ask for an adapter, and fall back to WebAssembly if WebGPU fails anyway.
  const gpu = (self.navigator as any).gpu;
  if (gpu && (await gpu.requestAdapter().catch(() => null))) {
    try {
      const run = await make("webgpu");
      self.postMessage({ type: "ready", device: "webgpu" });
      return run;
    } catch { /* fall through */ }
  }
  const run = await make("wasm");
  self.postMessage({ type: "ready", device: "wasm" });
  return run;
}

self.onmessage = async (e: MessageEvent<{ id: number; audio?: Float32Array }>) => {
  try {
    if (!asr) asr = pick();
    const run = await asr;
    if (!e.data.audio) return; // warm-up message
    const out: any = await run(e.data.audio);
    self.postMessage({ type: "text", id: e.data.id, text: (Array.isArray(out) ? out[0] : out).text.trim() });
  } catch (err: any) {
    asr = null; // let the next Start try again (e.g. after the network comes back)
    self.postMessage({ type: "error", message: String(err?.message ?? err) });
  }
};
