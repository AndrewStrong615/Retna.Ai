// Speech-to-text for the pipeline evaluation with the SAME library and model the EHR web app uses
// (ehr/web/lib/whisper.worker.ts: @huggingface/transformers, onnx-community/whisper-base.en, dtype q8 on the
// WebAssembly path). Here it runs under Node with onnxruntime-node (CPU), so numbers can differ slightly from a browser.
// Input (stdin JSON): {"model", "dtype", "local_model_path"?, "items": [{"id", "wav", "start_s", "end_s"}]}
// Output: one JSON line per item {"id", "text", "ms"}, after a first line {"ready": true, "load_ms"}.
import { readFileSync } from "node:fs";
import { pipeline, env } from "@huggingface/transformers";

const req = JSON.parse(readFileSync(0, "utf8"));
if (req.local_model_path) { env.localModelPath = req.local_model_path; env.allowRemoteModels = false; }

function wav16(path) {                       // 16-bit PCM mono WAV -> Float32Array (the files this suite writes)
  const b = readFileSync(path);
  let o = 12;
  let rate = 0, data = null;
  while (o < b.length) {
    const id = b.toString("ascii", o, o + 4), size = b.readUInt32LE(o + 4);
    if (id === "fmt ") rate = b.readUInt32LE(o + 12);
    if (id === "data") data = b.subarray(o + 8, o + 8 + size);
    o += 8 + size + (size % 2);
  }
  if (rate !== 16000 || !data) throw new Error(`${path}: need 16 kHz PCM`);
  const x = new Float32Array(data.length / 2);
  for (let i = 0; i < x.length; i++) x[i] = data.readInt16LE(2 * i) / 32768;
  return x;
}

const t0 = performance.now();
const asr = await pipeline("automatic-speech-recognition", req.model, { device: "cpu", dtype: req.dtype });
process.stdout.write(JSON.stringify({ ready: true, load_ms: Math.round(performance.now() - t0) }) + "\n");
const cache = new Map();
for (const it of req.items) {
  try {
    if (!cache.has(it.wav)) { cache.clear(); cache.set(it.wav, wav16(it.wav)); }
    const all = cache.get(it.wav);
    const a = Math.max(0, Math.floor(it.start_s * 16000)), z = Math.min(all.length, Math.ceil(it.end_s * 16000));
    const t = performance.now();
    const out = await asr(all.slice(a, z));
    const text = (Array.isArray(out) ? out[0] : out).text.trim();
    process.stdout.write(JSON.stringify({ id: it.id, text, ms: Math.round(performance.now() - t), audio_s: (z - a) / 16000 }) + "\n");
  } catch (err) {
    process.stdout.write(JSON.stringify({ id: it.id, error: String(err?.message ?? err).slice(0, 300) }) + "\n");
  }
}
