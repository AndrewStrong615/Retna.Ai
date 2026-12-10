// Speech-to-text that runs entirely in the browser (WebGPU if present, else WebAssembly).
// The model files download once from the Hugging Face hub and are then served from the
// browser cache; audio never leaves the device. Self-host the model files (env.localModelPath)
// to drop even that first download.
import { pipeline, type AutomaticSpeechRecognitionPipeline } from "@huggingface/transformers";

const MODEL = "onnx-community/whisper-base.en";
let asr: Promise<AutomaticSpeechRecognitionPipeline> | null = null;

function load() {
  if (!asr) {
    const device = (self.navigator as any).gpu ? "webgpu" : "wasm";
    asr = pipeline("automatic-speech-recognition", MODEL, {
      device,
      dtype: device === "webgpu" ? "fp32" : "q8",
      progress_callback: (p: any) => {
        if (p.status === "progress") self.postMessage({ type: "loading", progress: p.progress });
      },
    }) as Promise<AutomaticSpeechRecognitionPipeline>;
    asr.then(() => self.postMessage({ type: "ready", device }));
  }
  return asr;
}

self.onmessage = async (e: MessageEvent<{ id: number; audio?: Float32Array }>) => {
  const run = await load();
  if (!e.data.audio) return; // warm-up message
  const out: any = await run(e.data.audio);
  self.postMessage({ type: "text", id: e.data.id, text: (Array.isArray(out) ? out[0] : out).text.trim() });
};
