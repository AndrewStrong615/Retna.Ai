// Where to cut dictated speech, and which parts of it are speech at all. Pure functions on loudness: no microphone, no model (e2e/speech_unit.mjs).
// Why it matters: the model loses whole sentences without a word when a piece of audio begins in the middle of speech, so a piece ends in a pause.
export const RATE = 16000, FRAME = 320, FPS = RATE / FRAME;   // loudness is measured 50 times a second

/** Loudness (RMS) of every 20 ms. */
export function levels(x: Float32Array): number[] {
  const out: number[] = [];
  for (let i = 0; i + FRAME <= x.length; i += FRAME) { let s = 0; for (let k = i; k < i + FRAME; k++) s += x[k] * x[k]; out.push(Math.sqrt(s / FRAME)); }
  return out;
}

/** Louder than this = somebody speaks. From everything heard so far: quiet rooms and noisy ones have different limits. In doubt a sound counts as speech. */
export function speechLevel(history: number[]): number {
  if (!history.length) return 0.004;
  const s = [...history].sort((a, b) => a - b), floor = s[Math.floor(s.length * 0.08)], top = s[Math.floor(s.length * 0.92)];
  if (top < floor * 1.5) return s.length > 5 * FPS ? Math.max(top * 1.5, 0.004) : Math.max(floor * 0.5, 0.004);   // no ups and downs: five seconds of that are a fan, not a person; less may be a word
  return Math.max(0.0015, Math.min(Math.max(floor * 3, top * 0.08), floor + 0.22 * (top - floor)));
}

export const spoken = (lv: number[], limit: number, from = 0, to = lv.length) => { let n = 0; for (let i = Math.max(0, from); i < Math.min(lv.length, to); i++) if (lv[i] > limit) n++; return n / FPS; };

/** The quietest moment between two frames: within the quietest 0.2 s. */
export function quietest(lv: number[], from: number, to: number): number {
  let best = from, least = Infinity;
  for (let i = Math.max(0, from); i + 10 <= Math.min(lv.length, to); i++) { let s = 0; for (let k = 0; k < 10; k++) s += lv[i + k]; if (s < least) { least = s; best = i; } }
  for (let k = best, a = best; k < Math.min(lv.length, a + 10); k++) if (lv[k] < lv[best]) best = k;
  return best;
}

/** Frame at which the growing piece should be cut now, or 0 = keep listening. The longer it gets, the shorter a pause will do; the model takes 30 s at most. */
export function cutAt(lv: number[], limit: number): number {
  const secs = lv.length / FPS;
  if (secs < 4) return 0;
  let end = lv.length; while (end > 0 && lv[end - 1] <= limit) end--;
  if (lv.length - end >= 1.1 * FPS && spoken(lv, limit) >= 1) return end + Math.round(0.5 * FPS);   // the speaker has stopped for a moment: write it down now
  const need = secs >= 21 ? 0.1 : secs >= 17 ? 0.2 : secs >= 12 ? 0.35 : Infinity;   // not sooner: the model understands longer pieces better
  let best = 0, longest = 0;
  for (let i = 7 * FPS; i < lv.length; i++) {
    if (lv[i] > limit) continue;
    let k = i; while (k < lv.length && lv[k] <= limit) k++;
    if (k - i >= need * FPS && k - i >= longest) { longest = k - i; best = Math.floor((i + k) / 2); }
    i = k;
  }
  return best || (secs >= 27 ? quietest(lv, 12 * FPS, lv.length - FPS) : 0);
}

/** Length in seconds of the pause around a frame (0 = somebody speaks there). */
export function pauseAt(lv: number[], limit: number, frame: number): number {
  let a = Math.min(frame, lv.length - 1), b = a;
  if (a < 0 || lv[a] > limit) return 0;
  while (a > 0 && lv[a - 1] <= limit) a--; while (b < lv.length && lv[b] <= limit) b++;
  return (b - a) / FPS;
}
/** The middle of the last pause (0.2 s or more), or 0. */
export function lastPause(lv: number[], limit: number): number {
  for (let i = lv.length - 1, end = lv.length; i >= 0; i--) if (lv[i] > limit) { if (end - i - 1 >= 0.2 * FPS) return Math.floor((i + 1 + end) / 2); end = i; }
  return 0;
}
