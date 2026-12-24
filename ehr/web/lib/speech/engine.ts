// The speech model itself (Whisper base, English, 8-bit; 77 MB): one piece of audio (at most 30 s) -> its words and the moment each one was heard at.
// Used by the worker in the browser and, with the same library under Node, by the measuring scripts. The library is passed in, so both share this file.
import type { Decode, Token } from "./hear.ts";

export const MODEL = "onnx-community/whisper-base.en_timestamped";
export const BYTES = 93853021;   // all files in public/speech/ together, for the percentage while they are loaded (checked by speech_files.mjs)
const PREV = 50360, SOT = 50257, NO_TIMES = 50362, END = 50256, PROMPT_MAX = 222, WORDS_MAX = 200;
const HEADS = [[3, 3], [4, 7], [5, 1], [5, 5], [5, 7]];   // the attention heads that follow the sound (from the model's own settings), as [layer, head]
const FRAMES = 1500, SEC = 0.02;

/** When each word piece was heard: the cheapest path through (word piece x moment of sound), as the model's authors do it. `rows` = one row of attention per piece. */
export function align(rows: Float32Array[][], frames: number): number[] {
  const T = rows.length; if (!T) return [];
  const cost = new Float32Array(T * frames);
  for (let h = 0; h < HEADS.length; h++) for (let f = 0; f < frames; f++) {   // each moment is compared across the pieces, so a head that always stares at one moment counts for nothing
    let m = 0, v = 0; for (let t = 0; t < T; t++) m += rows[t][h][f]; m /= T;
    for (let t = 0; t < T; t++) v += (rows[t][h][f] - m) ** 2; const sd = Math.sqrt(v / T) || 1;
    for (let t = 0; t < T; t++) cost[t * frames + f] -= (rows[t][h][f] - m) / sd / HEADS.length;
  }
  const smooth = new Float32Array(cost.length), w: number[] = [];
  for (let t = 0; t < T; t++) for (let f = 0; f < frames; f++) { w.length = 0; for (let k = -3; k <= 3; k++) w.push(cost[t * frames + Math.min(frames - 1, Math.max(0, f + k))]); w.sort((a, b) => a - b); smooth[t * frames + f] = w[3]; }
  const D = new Float32Array(T * frames).fill(Infinity), from = new Uint8Array(T * frames);   // 0 = both, 1 = next piece, 2 = next moment
  for (let t = 0; t < T; t++) for (let f = 0; f < frames; f++) {
    const i = t * frames + f; if (!i) { D[0] = smooth[0]; continue; }
    const a = t && f ? D[i - frames - 1] : Infinity, b = t ? D[i - frames] : Infinity, c = f ? D[i - 1] : Infinity;
    const best = Math.min(a, b, c); D[i] = smooth[i] + best; from[i] = best === a ? 0 : best === b ? 1 : 2;
  }
  const at = new Array<number>(T).fill(0);
  for (let t = T - 1, f = frames - 1; t >= 0 && f >= 0;) { at[t] = f * SEC; const s = from[t * frames + f]; if (!t && !f) break; if (s !== 2) t--; if (s !== 1) f--; }
  return at;
}

export async function load(lib: any, options: Record<string, unknown>): Promise<Decode> {
  const [model, processor, tokenizer] = await Promise.all([lib.AutoModelForSpeechSeq2Seq.from_pretrained(MODEL, { dtype: "q8", ...options }), lib.AutoProcessor.from_pretrained(MODEL), lib.AutoTokenizer.from_pretrained(MODEL)]);
  let kept = "", keptIds: number[] = [];
  return async (audio, prompt) => {
    if (prompt !== kept) { kept = prompt; keptIds = prompt ? [PREV, ...tokenizer.encode(" " + prompt, { add_special_tokens: false }).map(Number).slice(-PROMPT_MAX)] : []; }
    const start = [...keptIds, SOT, NO_TIMES], { input_features } = await processor(audio);
    const out = await model.generate({ inputs: input_features, decoder_input_ids: start, max_new_tokens: WORDS_MAX, return_dict_in_generate: true, output_attentions: true });
    // the answer repeats what the model was given (the word list!): only what comes after it was heard
    const ids: number[] = out.sequences.tolist()[0].map(Number).slice(start.length), full = ids.length >= WORDS_MAX && ids.at(-1) !== END;
    while (ids.at(-1) === END) ids.pop();
    const frames = Math.max(1, Math.min(FRAMES, Math.ceil(audio.length / 320)));
    const rows = ids.map((_, k) => HEADS.map(([l, h]) => { const a = out.cross_attentions[k + 1]?.[l] ?? out.cross_attentions[k][l], [, , len, n] = a.dims, o = (h * len + len - 1) * n; return a.data.slice(o, o + frames) as Float32Array; }));
    const at = align(rows, frames), tokens: Token[] = [];
    let held: number[] = [];   // a character can be split over two pieces
    ids.forEach((id, k) => { held.push(id); const text = tokenizer.decode(held, { skip_special_tokens: true, clean_up_tokenization_spaces: false }); if (text.includes("\uFFFD") && k < ids.length - 1) return; tokens.push({ text, at: at[k] }); held = []; });
    return { tokens, full };
  };
}
