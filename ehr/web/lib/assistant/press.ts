// "Ask by voice": the doctor presses, asks and pauses. No "chart" is needed, and nothing between the press and the pause is dictated (lib/useDictation.ts cuts it out).
// Two decisions, both pure (e2e/assistant_unit.mjs): when is the question over, and what in it was asked.
import { FPS, spoken } from "../speech/cut.ts";
import { bare, questions, type Found } from "./ask.ts";

/** `lv` = loudness since the press. Over = something was said and then nothing for a moment; after a word or two ("Um", "The") the wait is longer. Nobody speaks at all, or it never gets quiet: over, too. */
export function ended(lv: number[], faint: number): boolean {
  const said = spoken(lv, faint), quiet = (secs: number) => lv.length >= secs * FPS && spoken(lv, faint, Math.floor(lv.length - secs * FPS)) < 0.06;
  return said < 0.25 ? lv.length >= 7 * FPS : quiet(said < 0.8 ? 1.7 : 0.9) || lv.length >= 15 * FPS;
}

const PUT = /\?\s*$|^\s*(?:and |so |also )?(?:what|when|why|who|which|how|where|was|were|did|does|do|has|have|had|is|are|show|open|any|list|tell me|find|close|repeat)\b/i, FILLER = /^(?:[\s.,!?]|\b(?:um+|uh+|hm+|mm+|er|erm|so|okay|ok|and|the|you)\b)*$/i;
const free = (words: string): Found => ({ what: "free", eye: null, words, start: 0, end: 0 });
// Ordinary ways to ask for what the assistant has an answer of its own for. Only here: nothing asked by press can be a dictated sentence, so these need no "chart" and no exact wording of theirs.
const SHE = "(?:she|he|they|the patient|this patient)", LAST = "(?: last time| last visit| at the last visit)";
const SAME: [RegExp, string][] = [
  [new RegExp(`^(?:what|which) (?:eye ?)?(?:drops?|medications?|medicines?|meds) (?:does ${SHE} (?:take|use)|(?:is|are) ${SHE} (?:taking|using))(?: now| currently| at the moment)?$`, "i"), "medications"],
  [new RegExp(`^(?:when was ${SHE} last (?:here|seen)|when did i last see ${SHE}|when did i last see (?:her|him|them)|what did (?:i|we) (?:do|decide|say|write|find)${LAST}|what happened${LAST})$`, "i"), "last visit"],
  [new RegExp(`^what did the (?:eye )?exam show${LAST}$`, "i"), "last exam"],
  [new RegExp(`^(?:any (?:eye )?(?:surger(?:y|ies)|operations?|procedures?|lasers?)|what (?:surgeries|operations|procedures|treatments) (?:has|have) ${SHE} had|(?:has|have) ${SHE} had (?:any )?(?:eye )?(?:surger(?:y|ies)|operations?|procedures?))$`, "i"), "show treatments"],
  [/^(?:what (?:is|was) the )?highest pressure ever$/i, "highest pressure"],
];
const plainly = (s: string) => { const t = bare(s).replace(/[\s.?!]+$/, ""); return SAME.find(([re]) => re.test(t))?.[1] ?? bare(s).replace(/\b(?:the )?right(?: eye)? and (?:the )?left eye\b|\b(?:the )?left(?: eye)? and (?:the )?right eye\b/i, "both eyes"); };
/** One of our wordings, whole? */
const known = (s: string): Found | null => { const q = questions(`Chart, ${plainly(s)}`); return q.length === 1 && q[0].start === 0 ? { ...q[0], words: s, start: 0, end: 0 } : null; };
// How a dictated sentence begins. The engine often writes only a comma between a question and the finding that is dictated right behind it: "Last pressure, right eye, cornea clear in the left eye."
const FINDING = /^(?:(?:the |a )?(?:(?:right|left|both) eyes?,? )?(?:lids?|lashes|lacrimal|conjunctivae?|sclerae?|corneas?|anterior chambers?|chambers?|iris|irides|lens(?:es)?|cataracts?|vitreous|discs?|optic|nerves?|cups?|macula[er]?|fovea|vessels|periphery|retinas?|pupils?|angles?|slit lamp|exam|fundus|dilated|pressure is|vision is|assessment|impression|plan|return|follow|start|stop|continue|refer)\b)/i;
/** The known question at the beginning of a sentence whose rest is plainly dictated. */
function before(s: string): { q: Found; rest: string } | null {
  for (const m of [...s.matchAll(/,\s+/g)].reverse()) { const rest = s.slice(m.index + m[0].length), q = FINDING.test(rest) && /\S\s+\S/.test(rest) && !/\?\s*$/.test(rest) ? known(s.slice(0, m.index).trim()) : null; if (q) return { q, rest }; }
  return null;
}
/** The questions in it. While somebody dictates (`live`), a sentence behind a question that is none itself is the doctor going on without a pause: it goes into the text (`rest`). */
export function heard(text: string, live: boolean): { asks: Found[]; rest: string } {
  const parts = (text.replace(/\b(dr|mr|mrs|ms)\.(?=\s)/gi, "$1").match(/[^.?!]*(?:[.?!](?!\s|$)[^.?!]*)*[.?!]*\s*/g) ?? []).filter((s) => s.trim()), asks: Found[] = [];
  if (FILLER.test(text)) return { asks, rest: "" };
  let i = 0;
  while (i < parts.length) {
    let n = Math.min(4, parts.length - i), q: Found | null = null;
    for (; n > 0 && !q; n--) q = known(parts.slice(i, i + n).join("").trim());          // the longest first: "Last pressure. Right eye."
    if (q) { asks.push(q); i += n + 1; continue; }
    const split = before(parts[i]); if (split) { asks.push(split.q); parts[i] = split.rest; break; }
    if (asks.length && !PUT.test(parts[i])) break;
    const mark = parts.slice(i).findIndex((s) => /\?\s*$/.test(s)), end = asks.length || mark >= 0 ? i + Math.max(0, mark) + 1 : parts.length;      // "She had a laser. When was that?"
    asks.push(free(parts.slice(i, end).join("").trim())); i = end;
  }
  const rest = parts.slice(i).join("").trim();
  if (rest && !live) { const q = asks.at(-1)!; q.words = `${q.words} ${rest}`; }         // nothing is being dictated: it is shown with the question
  return { asks, rest: live ? rest : "" };
}
