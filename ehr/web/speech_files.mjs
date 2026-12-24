// Puts the speech software next to the app (public/speech/, not in git), so dictation needs no other website: the model (Whisper base, English, 8-bit, 77 MB, at one
// fixed version, every file checked against its fingerprint) and the WebAssembly engine from node_modules. Runs before `npm run build`; files that are there and
// right are not fetched again. A build that cannot get them fails: an app without them cannot dictate. The public demo carries them too: from two other
// websites the first dictation took 100 MB in three steps, and stopped where one of them is blocked.
import { createHash } from "node:crypto";
import { copyFileSync, createWriteStream, existsSync, mkdirSync, readFileSync, renameSync, rmSync, statSync } from "node:fs";
import { dirname, join } from "node:path";
import { Readable } from "node:stream";
import { pipeline } from "node:stream/promises";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url)), OUT = join(HERE, "public/speech"), MODEL = "onnx-community/whisper-base.en_timestamped", VERSION = "fa239a41836c3305f6beec180e5940f3823ff5b8";
const FILES = {
  "config.json": "c8a0de5ed8a083565a4319db29d0c210fda35b4d6076c2d711cae53ae00f3cb1",
  "generation_config.json": "3479b1f44a07e41db799e22599222fee5816738036def94a39841cb9cdbb4120",
  "preprocessor_config.json": "a6a76d28c93edb273669eb9e0b0636a2bddbb1272c3261e47b7ca6dfdbac1b8d",
  "tokenizer.json": "5eb60cec1e77aeeb6869a2bb5a8e01a84c3fe5d072d75369343021fe6f5310d0",
  "tokenizer_config.json": "93879c3dccdd4b976f709acd85b44778873f30c275e67026f30ca1e4c975230c",
  "onnx/encoder_model_quantized.onnx": "9b4d25507aef3d3a8d718695b8adcb0488e66aad8e884333c3fa73a1c3baa906",
  "onnx/decoder_model_merged_quantized.onnx": "afa8065a5f023f6e524417f9459cc09969023dd38149cd4dce16628b2c3a1773",
};
const right = (path, sum) => existsSync(path) && createHash("sha256").update(readFileSync(path)).digest("hex") === sum;
for (const [name, sum] of Object.entries(FILES)) {
  const to = join(OUT, MODEL, name);
  if (right(to, sum)) continue;
  mkdirSync(dirname(to), { recursive: true });
  for (let go = 1; ; go++) try {
    const r = await fetch(`https://huggingface.co/${MODEL}/resolve/${VERSION}/${name}`);
    if (!r.ok) throw new Error(`${r.status}`);
    await pipeline(Readable.fromWeb(r.body), createWriteStream(to + ".part"));
    if (!right(to + ".part", sum)) throw new Error("not the expected file");
    renameSync(to + ".part", to); console.log(`speech files: ${name}`); break;
  } catch (e) { rmSync(to + ".part", { force: true }); if (go === 3) { console.error(`speech files: ${name} could not be fetched (${e.message})`); process.exit(1); } await new Promise((ok) => setTimeout(ok, 2000 * go)); }
}
for (const f of ["ort-wasm-simd-threaded.mjs", "ort-wasm-simd-threaded.wasm"]) copyFileSync(join(HERE, "node_modules/onnxruntime-web/dist", f), join(OUT, f));
const all = [...Object.keys(FILES).map((f) => join(OUT, MODEL, f)), ...["ort-wasm-simd-threaded.mjs", "ort-wasm-simd-threaded.wasm"].map((f) => join(OUT, f))].reduce((n, f) => n + statSync(f).size, 0);
if (!readFileSync(join(HERE, "lib/speech/engine.ts"), "utf8").includes(`BYTES = ${all};`)) { console.error(`speech files: ${all} bytes, so BYTES in lib/speech/engine.ts is wrong (the percentage people see)`); process.exit(1); }
console.log("speech files: ready");
