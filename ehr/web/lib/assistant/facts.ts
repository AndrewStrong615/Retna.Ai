// A fact about the patient told to the assistant: "He is allergic to brimonidine.", "She stopped the drops herself." It is no question, so it is never answered with a search.
// This file only says which sentences are told and not asked; what they do is in useFacts.ts, and what counts in the drug checks is the server's word (backend/app/told_facts.py).
// When in doubt a sentence is a question, as before.
import { questions } from "./ask.ts";

export type Kind = /** a statement */ "says" | /** "Put sulfa on the allergy list." */ "list" | /** "Latex allergy": a question or a fact, so it is looked up AND offered */ "maybe" | /** "Target 18" */ "target";
export type Fact = { kind: Kind; say: string; /** as it was said */ raw?: string; eye?: "OD" | "OS" };

const P = "(?:he|she|they|(?:the |this |my |our )?(?:patient|pt))", KIN = "(?:mother|mom|father|dad|parents?|brother|sister|son|daughter|wife|husband|spouse|partner|aunt|uncle|cousin|grandmother|grandfather|child|children|family|caregiver)";
const VERB = "(?:is|are|was|were|isn't|aren't|wasn't|has|had|have|hasn't|hadn't|takes?|took|uses?|used|stop(?:s|ped)?|start(?:s|ed)?|gets?|got|cannot|can(?:'t| not)|could(?:n't| not)|does(?:n't| not)|did(?:n't| not)|do(?:n't| not)|won't|may|might|react(?:s|ed)|smokes?|drinks?|drives?|lives?|works?|moved|quit|ran|wants?|wanted|says?|said|feels?|felt|den(?:y|ies|ied)|reports?|reported|complain(?:s|ed)|notic(?:es|ed)|sees?|saw|wears?|wore|forgets?|forgot|miss(?:es|ed)|needs?|prefers?|preferred|lost|fell|went|tried|tolerates?|tolerated|makes?|made|gives?|gave|causes?|caused|hurts?|burns?|burned|stings?|stung|itches|helps?|helped|died|keeps?|kept|never|only|also|still|now|no longer)";
const re = (s: string) => new RegExp(s, "i");
const SAYS = [
  re(`^${P}(?:'s|'ve|'d) \\S`), re(`^${P} (?:(?:also|now|just|really|recently|actually|always|probably|reportedly) )*${VERB} \\S`), re(`^(?:he|she) \\w+(?:ed|s)\\b.* \\S`),
  re(`^(?:(?:his|her|their|the) )?${KIN} ${VERB} \\S`), re(`^(?:his|her|their|the) (?:[\\w-]+ ){1,4}${VERB} \\S`),
  re("^(?:i|we) (?:(?:already|also|just) )?(?:stopped|started|told|gave|spoke|talked|discussed|increased|decreased|changed|switched|asked|explained|advised|recommended|counsel+ed)\\b \\S"),
  re("^(?:(?:also|now|very|severely) )*allergic to \\S"), re("^(?:new |known |drug )*allergy(?:,|:| to) ?\\S"), re("^(?:denies|denied|no longer|not (?:taking|using|on|allergic)|only (?:uses|takes|using|taking)) \\S"),
  re("^[\\w-]+(?: [\\w-]+)? (?:makes|made|gives|gave|causes|caused|burns|burned|stings|stung|bothers|bothered|irritates|irritated|upsets) (?:him|her|his|them|their)\\b"),
];
const LIST = [re("^(?:please )?(?:note|record|write down|put down|add|enter|document) (?:an? |the |her |his |their )?(?:new )?(?:drug )?allergy(?: to|,|:| for) ?\\S"), re("^(?:please )?(?:put|add|enter|note|record) .+ (?:to|on|onto|in) (?:the |her |his |their )?(?:allergy list|allergies|list of allergies|problem list|problems|list of problems)$")];
const MAYBE = re("^(?:(?:new|known|severe|bad) )*(?!(?:any|other|no|food|drug|all|the|her|his|their|eye|seasonal|family|more|which|what)\\b)[a-z][\\w-]+(?: (?!and\\b|or\\b)[a-z][\\w-]+)? allergy$");
const EYES = "(?:,? (?:in |for )?(?:the )?(right|left|both)(?: eyes?)?|,? (od|os|ou|o\\.d\\.|o\\.s\\.|o\\.u\\.))", N = "\\d{1,2}(?: ?(?:mm ?hg|or (?:less|lower|below)))?";
const TARGET = [re(`^(?:please )?(?:(?:set|make|change|lower|raise|put|new) )?(?:(?:the|his|her|their|new) )*(?:target|goal)(?: (?:eye )?pressure| iop)?${EYES}?(?: (?:is|to|of|at|now)|:|,)* ?${N}${EYES}?$`),
  re(`^(?:please )?(?:set|change|lower|raise) (?:(?:the|his|her|their|a|new) )*target(?: (?:eye )?pressure| iop)?${EYES}?$`)];
// asked, whatever follows: also without its question mark ("has she had a laser")
const ASKED = /\?\s*$|^(?:and |so |ok(?:ay)? )?(?:is|are|was|were|does|do|did|has|have|had|can|could|should|would|will|may|any|what|whats|which|when|where|who|whos|whose|why|how|show|list|open|close|find|look|search|check|compare|tell|give|pull|bring|summarize|catch|read|repeat|i (?:want|need)|we (?:want|need))\b|\b(?:which|what|whats|whose|how (?:many|much|often|long|old))\b|\b(?:when|why|where|who|how|last)$/i;

const flat = (s: string) => s.replace(/\u2019/g, "'").replace(/\s+/g, " ").trim(), core = (s: string) => flat(s).replace(/^(?:(?:oh|ok(?:ay)?|by the way|also|and|fyi|so|well|note that|please note(?: that)?),? )+/i, "").replace(/[\s.!]+$/, "");
/** One sentence. null: not surely told. */
export function fact(sentence: string): Fact | null {
  const s = core(sentence); if (!s || /[\ue000-\uf8ff]/.test(s) || ASKED.test(flat(sentence))) return null;
  const say = `${s[0].toUpperCase()}${s.slice(1)}.`, t = TARGET.map((r) => s.match(r)).find(Boolean);
  if (t) return { kind: "target", say, eye: t.slice(1).some((x) => /^(?:left|o\.?s\.?)$/i.test(x ?? "")) ? "OS" : "OD" };
  if (LIST.some((r) => r.test(s))) return { kind: "list", say };
  if (questions(`Chart, ${s}`).length) return null;      // a wording the page answers itself
  return SAYS.some((r) => r.test(s)) ? { kind: "says", say } : MAYBE.test(s) ? { kind: "maybe", say } : null;
}
const PIECES = /[^.!?\n]*(?:[.!?](?!\s|$)[^.!?\n]*)*[.!?\n]*\s*/g;
/** What of a text is told, and what is left of it, in order. What is said right behind a fact belongs to it ("Sorry, penicillin.", "Hives."), unless it stands `alone`: a question that is
 *  known, an instruction. */
export function facts(text: string, alone: (s: string) => boolean): { told: Fact[]; rest: string } {
  const told: Fact[] = [], rest: string[] = []; let open: Fact | null = null;
  for (const raw of text.match(PIECES) ?? []) {
    const s = raw.trim(); if (!s) continue;
    const known = fact(s), f = known && known.kind !== "list" && alone(s) ? null : known;
    if (f) { f.raw = s; told.push(f); open = f.kind === "says" || f.kind === "list" ? f : null; continue; }
    if (open && !ASKED.test(flat(s)) && !alone(s)) { open.say += ` ${/[.!]$/.test(s) ? s : `${s}.`}`; open.raw += ` ${s}`; continue; }
    open = null; rest.push(raw.trimEnd());
  }
  return { told, rest: rest.join(" ") };
}
/** Is this statement about an allergy? Then the page says that no list was changed. */
export const ofAllergy = (s: string) => /allerg|cannot tolerate|can't tolerate|reaction to/i.test(s);
