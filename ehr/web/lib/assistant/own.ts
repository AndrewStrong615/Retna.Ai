// The assistant's own voice must never get into the dictation, and nothing the doctor says while it speaks may be lost. So what the microphone took in during an
// answer is heard on its own and compared with the answer. Pure (e2e/assistant_unit.mjs).
import { alike, sound } from "../speech/names.ts";

const ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(" ");
const TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split(" ");
const TH: Record<string, number> = { first: 1, second: 2, third: 3, fifth: 5, eighth: 8, ninth: 9, twelfth: 12 };
function value(w: string): number | null {
  const plain = w.replace(/ieth$/, "y").replace(/th$/, "");
  if (/^\d+$/.test(w)) return Number(w);
  if (TH[w] !== undefined) return TH[w];
  const one = ONES.indexOf(ONES.includes(w) ? w : plain), ten = TENS.indexOf(TENS.includes(w) ? w : plain);
  return one >= 0 ? one : ten >= 0 ? 20 + ten * 10 : w === "oh" ? 0 : null;
}
/** Words and digits; numbers said in words become digits, and neighbours run together: the engine writes "20 25" as "2025" and "November 3rd 18" as "November 318". */
export function norm(s: string): string[] {
  const out: string[] = []; let tens = false;
  for (const w of s.toLowerCase().replace(/(\d)(?:st|nd|rd|th|s)\b/g, "$1").match(/\d+|[a-z]+/g) ?? []) {
    const n = value(w);
    if (n === null) { out.push(w); tens = false; continue; }
    const p = out.at(-1), num = String(n);
    if (p && /^\d+$/.test(p)) out[out.length - 1] = tens && num.length === 1 && n ? p.slice(0, -1) + num : p + num; else out.push(num);
    tens = /[a-z]/.test(w) && n >= 20 && n % 10 === 0;
  }
  return out;
}
const EYE = new Set("right write rite ride rate wright bright".split(" ")), I = new Set("eye eyes i ey".split(" "));
const fits = (heard: string, said: string) => heard === said || (EYE.has(heard) && said === "right") || (I.has(heard) && said === "eye")
  || (/^\d+$/.test(heard) ? /^\d+$/.test(said) && said.includes(heard) : !/\d/.test(said) && alike(sound(heard), sound(said)) >= 0.6);
/** true: every word that was heard stands in the answer, in its order. Then it was the answer's own voice, and nobody else's. */
export function own(answer: string, heard: string): boolean {
  const a = norm(answer.replace(/\bH D\b/g, "HD")); let i = 0;
  return norm(heard).every((w) => { while (i < a.length && !fits(w, a[i])) i++; return i++ < a.length; });
}
const top = (lv: number[], q: number) => (lv.length ? [...lv].sort((a, b) => a - b)[Math.min(lv.length - 1, Math.floor(lv.length * q))] : 0);
/** What to do with the sound of an answer. drop = nothing but a trace of the voice; keep = somebody may have spoken: the sound is kept and the physician decides; mute = the microphone
 *  hears the voice as loud as a person, and then the engine writes the answer only and says nothing about who spoke over it (10 of 34 tries): keep it, and never speak again in this visit. */
export function judge(answer: string, heard: string, lost: boolean, during: number[], doctor: number[]): "drop" | "keep" | "mute" {
  if (!heard.trim()) return lost ? "keep" : "drop";
  const mine = own(answer, heard);
  if (mine && !lost && top(during, 0.95) < 0.25 * top(doctor, 0.92)) return "drop";
  return mine || own(heard, answer) ? "mute" : "keep";
}
