// From a piece of audio to its words, and the honest part: which speech got NO words.
// The model sometimes writes nothing for ten seconds of clear speech. Its attention says at which moment it was "listening" for each word, so a long stretch
// of speech between two words is a passage it dropped. Then the piece is heard again (without the word list, then in halves); what still has no words is
// reported in `lost`, never passed over. No model in here: `decode` is the worker's (lib/whisper.worker.ts), or a test's (e2e/speech_unit.mjs).
import { FPS, levels, quietest, RATE, spoken } from "./cut.ts";
import { alike, PARTS, sound } from "./names.ts";

export type Token = { text: string; at: number };                            // `at` = seconds from the start of the piece
export type Decode = (audio: Float32Array, prompt: string) => Promise<{ tokens: Token[]; full: boolean }>;   // full = it stopped because it ran out of room
export type Lost = { at: number; from: number; to: number };                 // `at` = place in the text; from / to = seconds in the piece
export type Heard = { text: string; lost: Lost[]; doubt: boolean };         // doubt = worth hearing again (a preview is heard only once)
// Seconds of low speech (cut.ts faintLevel) that may stand without words, and seconds of plain speech that a whole piece may hold when nothing at all was written.
const FAINT = 2.2, EMPTY = 0.7;
// At most this often is one piece given to the model: a slow tablet must not wait a minute for the last words.
const TRIES = 8;
// Seconds of speech that one written word, or one comma or full stop, may stand for. Measured on good pieces: at most 0.9 and 0.48; a dropped "Recheck in two days." left 0.8 on the full stop.
const WORD = { doubt: 1.05, lost: 1.2 }, STOP = { doubt: 0.45, lost: 0.6 };   // in doubt it is heard again; lost = the physician is told
// Two short words before a pause ("Left eye.", three seconds, "The macula is flat.") are too short for the numbers above, and in 19 of 408 recordings they were gone.
// So speech that stands alone (0.3 s of it, with 0.8 s of silence on both sides) needs a word of its own.
const ALONE = { speech: 0.3, quiet: 0.8, near: 0.3 };

// What the model writes for a cough, a door or silence: never a finding.
const NOISE = /^(?:you|bye|sighs?|coughs?|thanks?(?: you)?(?: very much| so much| for watching)?|(?:please )?subscribe|okay|oh|hmm*|uh|um)[.!]?$/i;
const clean = (s: string) => s.replace(/\[[^\]]*\]|\([^)]*(?:sigh|music|cough|laugh|applause|silence|inaudible|blank)[^)]*\)|[♪*]/gi, " ").replace(/\s+/g, " ").trim();
const plain = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, " ").trim().split(" ");

/** The model repeated its word list instead of listening: five words of it in a row, or nothing but words of it (for breathing it wrote "Vabysmo, Vabysmo"). Then it listens without the list. */
export function echoes(text: string, prompt: string): boolean {
  const t = plain(text), p = ` ${plain(prompt).join(" ")} `;
  for (let i = 0; i + 5 <= t.length; i++) if (p.includes(` ${t.slice(i, i + 5).join(" ")} `)) return true;
  return t.every((w) => p.includes(` ${w} `));
}
/** The same few words over and over: stuck. */
export function loops(text: string): boolean {
  const t = plain(text);
  for (let n = 1; n <= 8; n++) for (let i = 0, run = 0; i + n < t.length; i++) { run = t[i] === t[i + n] ? run + 1 : 0; if (run >= Math.max(3 * n, 5)) return true; }
  return false;
}

const digits = (s = "") => (s.match(/\d/g) ?? []).length;
// Hearing again must never cost what was already there: "415" cut in the middle comes back as "450. 15", "Discontinue timolol" as "Timolol". So every word of the first
// hearing has to come again, in order: numbers, drugs and the words that turn an order round exactly, the others at least by their sound. Else the first one stays, with its mark.
const SMALL = new Set("a an the and of in is are was were be been to for at on with there it that this has have had she he her his they we i you as by so or but um uh".split(" "));
const EXACT = new Set("stop stopped start started hold continue discontinue discontinued increase decrease reduce add switch changed taper avoid restart resume refer return recheck inject injected no not never without none neither nor cannot cant dont doesnt didnt isnt wont denies off right left both once twice daily weekly od os ou".split(" "));
const COUNT = "zero one two three four five six seven eight nine ten eleven twelve".split(" ");
export function keepsWords(old: string, now: string): boolean {
  const pick = (s: string) => (s.replace(/(\d),(?=\d{3})/g, "$1").replace(/['’]/g, "").toLowerCase().match(/\d+|[a-z]+/g) ?? []).map((w) => (COUNT.includes(w) ? String(COUNT.indexOf(w)) : w)).filter((w) => !SMALL.has(w));
  const fits = (a: string, b: string) => a === b || (!/\d/.test(a + b) && !EXACT.has(a) && !EXACT.has(b) && !PARTS.has(a) && alike(sound(a), sound(b)) >= 0.6);
  const n = pick(now); let i = 0;
  return pick(old).every((x) => { while (i < n.length && !fits(x, n[i])) i++; return i++ < n.length; });
}

type Hole = { from: number; to: number; after: number; sure: boolean; alone?: boolean };
type Take = { tokens: Token[]; holes: Hole[]; missing: number };
/** Speech that stands alone and got no word. The model puts its first word at 0.00 whenever it was spoken, so that one is judged by where the next begins. */
function orphans(tokens: Token[], lv: number[], limit: number): Hole[] {
  const word = (t?: Token) => !!t && /\w/.test(t.text), out: Hole[] = [], said = tokens.map((t, i) => ({ t, i })).filter(({ t }) => t.text.trim());
  if (!said.some(({ t }) => word(t))) return out;   // a piece without any word is judged as a whole
  for (let i = 0, nth = 0; i < lv.length; i++) {
    if (lv[i] <= limit) continue;
    let end = i, n = 0; for (let k = i; k < lv.length && k - end < ALONE.quiet * FPS; k++) if (lv[k] > limit) { end = k; n++; }
    const from = i / FPS, to = (end + 1) / FPS, near = (at: number) => at >= from - ALONE.near && at <= to + ALONE.near; i = end;
    if (n < ALONE.speech * FPS) continue;
    const opening = nth++ === 0 && said[0].t.at <= 0.05 ? said[0].t : null, next = said[1]?.t;   // the word at 0.00: of this speech, or of what comes after it?
    if (said.some(({ t }) => word(t) && t.at > 0.05 && near(t.at)) || (word(opening ?? undefined) && (!word(next) || next.at <= to + ALONE.near))) continue;
    out.push({ from, to, after: opening ? 0 : said.find(({ t }) => t.at > to)?.i ?? tokens.length, sure: false, alone: true });
  }
  return out;
}
const write = (t: Take) => t.tokens.map((k) => k.text).join("");
function judge(tokens: Token[], lv: number[], limit: number, faint: number, bad: boolean): Take {
  const total = lv.length / FPS;
  tokens = bad ? [] : tokens.filter((t) => !/^\s*\[.*\]\s*$/.test(t.text));   // "[BLANK_AUDIO]" is no word
  const text = clean(tokens.map((t) => t.text).join(""));
  const said = plain(text).length, noise = NOISE.test(text), empty = Math.max(EMPTY, noise ? 0.35 * said : 0);   // "Thank you very much" to the patient is nothing lost; two seconds behind a "Thank you" are
  if (!text || noise || (said < 3 && spoken(lv, faint) < 0.06)) tokens = [];   // a word or two for a sound that was hardly there: invented
  const holes: Take["holes"] = []; let missing = 0;
  for (let i = 0; i <= tokens.length; i++) {
    const from = i ? tokens[i - 1].at : 0, to = i < tokens.length ? tokens[i].at : total, s = spoken(lv, limit, Math.floor(from * FPS), Math.ceil(to * FPS)), low = spoken(lv, faint, Math.floor(from * FPS), Math.ceil(to * FPS));
    const most = i && /^[\s.,;:!?]+$/.test(tokens[i - 1].text) && !/^\d/.test(tokens[i]?.text ?? "") ? STOP : WORD;   // the point of "0.7" is spoken
    // a number is a few signs but many words: "415" = four hundred and fifteen. And a piece without any word needs less to be told.
    const more = 0.35 * Math.max(0, digits(tokens[i - 1]?.text) + digits(tokens[i]?.text) - 1), sure = s > most.lost + more || low - s > FAINT || (!tokens.length && s > empty);
    if (sure || s > most.doubt + more || (bad && s > 0.06)) { holes.push({ from, to, after: i, sure }); missing += Math.max(s, low - s > FAINT ? low : 0); }
  }
  for (const o of orphans(tokens, lv, limit)) if (!holes.some((h) => h.from < o.to && o.from < h.to)) { holes.push(o); missing += spoken(lv, limit, Math.floor(o.from * FPS), Math.ceil(o.to * FPS)); }
  return { tokens, holes: holes.sort((a, b) => a.from - b.from), missing };
}

export async function hear(decode: Decode, audio: Float32Array, prompt: string, limit: number, final = true, faint = limit): Promise<Heard> {
  let left = TRIES;
  const take = async (x: Float32Array, p: string, depth: number): Promise<Take> => {
    const lv = levels(x), once = async (pr: string) => { left--; const r = await decode(x, pr), t = r.tokens.map((k) => k.text).join(""); return judge(r.tokens, lv, limit, faint, r.full || loops(t) || (!!pr && echoes(t, pr))); };
    let best = await once(p);
    if (!final || !best.holes.length || left < 1) return best;
    // Only speech that stood alone is in question: the first hearing stays unless there are MORE words now. The same number is no gain ("Plan" came back as "planned"), and no
    // proof either: once only the moments had moved, and "Left eye." was gone for good. Then the halves decide.
    const alone = best.holes.length > 0 && best.holes.every((h) => h.alone), count = (...t: Take[]) => t.reduce((n, x) => n + plain(write(x)).filter(Boolean).length, 0);
    if (p) { const again = await once(""); if ((alone ? count(again) > count(best) : again.missing < best.missing) && keepsWords(write(best), write(again))) best = again; }
    if (!best.holes.length || depth >= 2 || left < 2 || x.length < 4 * RATE) return best;
    // Halves, cut in a quiet place at the edge of the passage that got no words
    const h = best.holes.reduce((a, b) => (b.to - b.from > a.to - a.from ? b : a)), n = lv.length;
    const mid = h.alone ? (h.from > 2.5 ? h.from - ALONE.quiet / 2 : h.to + ALONE.quiet / 2) : h.from > 2 && h.from < n / FPS - 2 ? h.from : h.to > 2 && h.to < n / FPS - 2 ? h.to : n / FPS / 2;
    const cut = quietest(lv, Math.max(FPS, Math.floor((mid - 1.5) * FPS)), Math.min(n - FPS, Math.ceil((mid + 1.5) * FPS))), s = cut / FPS;
    const a = await take(x.slice(0, cut * (RATE / FPS)), p, depth + 1), b = await take(x.slice(cut * (RATE / FPS)), p, depth + 1);
    if ((alone && best.holes.every((h) => h.alone) ? count(a, b) <= count(best) && ![...a.holes, ...b.holes].some((k) => k.sure) : a.missing + b.missing >= best.missing) || !keepsWords(write(best), `${write(a)} ${write(b)}`)) return best;
    const tokens = [...a.tokens, ...b.tokens.map((t, i) => ({ text: i || !a.tokens.length ? t.text : " " + t.text.trimStart(), at: t.at + s }))];
    const holes = [...a.holes, ...b.holes.map((k) => ({ ...k, from: k.from + s, to: k.to + s, after: k.after + a.tokens.length }))];
    // the cut may have split one passage without words into two that are each too short to be told: look at the whole once more
    for (const k of judge(tokens, lv, limit, faint, false).holes) if (k.sure && !holes.some((o) => o.sure && o.from < k.to && k.from < o.to)) holes.push(k);
    return { tokens, holes: holes.sort((x, y) => x.from - y.from), missing: a.missing + b.missing };
  };
  const r = await take(audio, prompt, 0);
  // A passage is missing between two whole words: after the word that was being written
  const text = clean(r.tokens.map((t) => t.text).join(""));
  const lost = r.holes.filter((h) => h.sure).map((h) => {
    let k = h.after; while (k < r.tokens.length && k > 0 && !/^\s/.test(r.tokens[k].text)) k++;
    return { at: Math.min(text.length, clean(r.tokens.slice(0, k).map((t) => t.text).join("")).length), from: h.from, to: h.to };
  });
  return { text, lost, doubt: r.holes.length > 0 };
}
