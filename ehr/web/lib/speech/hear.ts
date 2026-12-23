// From a piece of audio to its words, and the honest part: which speech got NO words.
// The model sometimes writes nothing for ten seconds of clear speech. Its attention says at which moment it was "listening" for each word, so a long stretch
// of speech between two words is a passage it dropped. Then the piece is heard again (without the word list, then in halves); what still has no words is
// reported in `lost`, never passed over. No model in here: `decode` is the worker's (lib/whisper.worker.ts), or a test's (e2e/speech_unit.mjs).
import { FPS, levels, quietest, RATE, spoken } from "./cut.ts";

export type Token = { text: string; at: number };                            // `at` = seconds from the start of the piece
export type Decode = (audio: Float32Array, prompt: string) => Promise<{ tokens: Token[]; full: boolean }>;   // full = it stopped because it ran out of room
export type Lost = { at: number; from: number; to: number };                 // `at` = place in the text; from / to = seconds in the piece
export type Heard = { text: string; lost: Lost[] };
// Seconds of speech that one written word, or one comma or full stop, may stand for. Measured on good pieces: at most 0.85 and 0.3; a dropped "Recheck in two days." left 0.8 on the full stop.
const WORD = { doubt: 1.1, lost: 1.3 }, STOP = { doubt: 0.45, lost: 0.7 };   // in doubt it is heard again; lost = the physician is told

// What the model writes for a cough, a door or silence: never a finding.
const NOISE = /^(?:you|bye|sighs?|coughs?|thanks?(?: you)?(?: very much| so much| for watching)?|(?:please )?subscribe|okay|oh|hmm*|uh|um)[.!]?$/i;
const clean = (s: string) => s.replace(/\[[^\]]*\]|\([^)]*(?:sigh|music|cough|laugh|applause|silence|inaudible|blank)[^)]*\)|[♪*]/gi, " ").replace(/\s+/g, " ").trim();
const plain = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, " ").trim().split(" ");

/** The model repeated its word list instead of listening. */
export function echoes(text: string, prompt: string): boolean {
  const t = plain(text), p = ` ${plain(prompt).join(" ")} `;
  for (let i = 0; i + 5 <= t.length; i++) if (p.includes(` ${t.slice(i, i + 5).join(" ")} `)) return true;
  return false;
}
/** The same few words over and over: stuck. */
export function loops(text: string): boolean {
  const t = plain(text);
  for (let n = 1; n <= 8; n++) for (let i = 0, run = 0; i + n < t.length; i++) { run = t[i] === t[i + n] ? run + 1 : 0; if (run >= Math.max(3 * n, 5)) return true; }
  return false;
}

type Take = { tokens: Token[]; holes: { from: number; to: number; after: number; sure: boolean }[]; missing: number };
function judge(tokens: Token[], lv: number[], limit: number, bad: boolean): Take {
  const total = lv.length / FPS;
  if (bad) tokens = [];
  const text = clean(tokens.map((t) => t.text).join(""));
  if (NOISE.test(text)) tokens = [];
  const holes: Take["holes"] = []; let missing = 0;
  for (let i = 0; i <= tokens.length; i++) {
    const from = i ? tokens[i - 1].at : 0, to = i < tokens.length ? tokens[i].at : total, s = spoken(lv, limit, Math.floor(from * FPS), Math.ceil(to * FPS));
    const most = i && /^[\s.,;:!?]+$/.test(tokens[i - 1].text) && !/^\s*\d/.test(tokens[i]?.text ?? "") ? STOP : WORD;   // the point of "0.7" is spoken
    if (s > most.doubt) { holes.push({ from, to, after: i, sure: s > most.lost }); missing += s; }
  }
  return { tokens, holes, missing };
}

export async function hear(decode: Decode, audio: Float32Array, prompt: string, limit: number, final = true): Promise<Heard> {
  const take = async (x: Float32Array, p: string, depth: number): Promise<Take> => {
    const lv = levels(x), once = async (pr: string) => { const r = await decode(x, pr), t = r.tokens.map((k) => k.text).join(""); return judge(r.tokens, lv, limit, r.full || loops(t) || (!!pr && echoes(t, pr))); };
    let best = await once(p);
    if (!final || !best.holes.length) return best;
    if (p) { const again = await once(""); if (again.missing < best.missing) best = again; }
    if (!best.holes.length || depth >= 2 || x.length < 4 * RATE) return best;
    // Halves, cut in a quiet place at the edge of the passage that got no words
    const h = best.holes.reduce((a, b) => (b.to - b.from > a.to - a.from ? b : a)), n = lv.length;
    const mid = h.from > 2 && h.from < n / FPS - 2 ? h.from : h.to > 2 && h.to < n / FPS - 2 ? h.to : n / FPS / 2;
    const cut = quietest(lv, Math.max(FPS, Math.floor((mid - 1.5) * FPS)), Math.min(n - FPS, Math.ceil((mid + 1.5) * FPS))), s = cut / FPS;
    const a = await take(x.slice(0, cut * (RATE / FPS)), p, depth + 1), b = await take(x.slice(cut * (RATE / FPS)), p, depth + 1);
    if (a.missing + b.missing >= best.missing) return best;
    return { tokens: [...a.tokens, ...b.tokens.map((t, i) => ({ text: i || !a.tokens.length ? t.text : " " + t.text.trimStart(), at: t.at + s }))],
      holes: [...a.holes, ...b.holes.map((k) => ({ ...k, from: k.from + s, to: k.to + s, after: k.after + a.tokens.length }))], missing: a.missing + b.missing };
  };
  const r = await take(audio, prompt, 0);
  // A passage is missing between two whole words: after the word that was being written
  const text = clean(r.tokens.map((t) => t.text).join(""));
  const lost = r.holes.filter((h) => h.sure).map((h) => {
    let k = h.after; while (k < r.tokens.length && k > 0 && !/^\s/.test(r.tokens[k].text)) k++;
    return { at: Math.min(text.length, clean(r.tokens.slice(0, k).map((t) => t.text).join("")).length), from: h.from, to: h.to };
  });
  return { text, lost };
}
