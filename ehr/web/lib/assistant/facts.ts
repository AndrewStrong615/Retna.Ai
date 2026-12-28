// A fact about the patient told to the assistant: "He is allergic to brimonidine.", "She stopped the drops herself." It is no question, so it is never answered with a search.
// This file only says which sentences are told and not asked; what they do is in useFacts.ts, and what counts in the drug checks is the server's word (backend/app/told_facts.py).
// When in doubt a sentence is a question, as before.
import { questions } from "./ask.ts";
import { sentences } from "./press.ts";

export type Kind = /** a statement */ "says" | /** "Put sulfa on the allergy list." */ "list" | /** "Latex allergy": a question or a fact, so it is looked up AND offered */ "maybe" | /** "Target 18" */ "target";
export type Fact = { kind: Kind; say: string; /** what stands in the same words and is no fact itself: it may be a finding */ also?: string[]; eye?: "OD" | "OS" };

const P = "(?:he|she|they|(?:the |this |my |our )?(?:patient|pt)|(?:mr|mrs|ms|miss)\\.? [\\w-]+)", KIN = "(?:mother|mom|father|dad|parents?|brother|sister|son|daughter|wife|husband|spouse|partner|aunt|uncle|cousin|grandmother|grandfather|child|children|family|caregiver)";
const VERB = "(?:is|are|was|were|isn't|aren't|wasn't|has|had|have|hasn't|hadn't|takes?|took|uses?|used|stop(?:s|ped)?|start(?:s|ed)?|gets?|got|cannot|can(?:'t| not)|could(?:n't| not)|does(?:n't| not)|did(?:n't| not)|do(?:n't| not)|won't|may|might|react(?:s|ed)|smokes?|drinks?|drives?|lives?|works?|moved|quit|ran|wants?|wanted|says?|said|told|tells|feels?|felt|den(?:y|ies|ied)|reports?|reported|complain(?:s|ed)|notic(?:es|ed)|sees?|saw|wears?|wore|forgets?|forgot|miss(?:es|ed)|needs?|prefers?|preferred|lost|fell|went|tried|tolerates?|tolerated|makes?|made|gives?|gave|causes?|caused|hurts?|burns?|burned|stings?|stung|itches|helps?|helped|died|keeps?|kept|never|only|also|still|now|no longer)";
const re = (s: string) => new RegExp(s, "i");
const SAYS = [
  re(`^${P}(?:'s|'ve|'d) \\S`), re(`^${P} (?:(?:also|now|just|really|recently|actually|always|probably|reportedly) )*${VERB} \\S`), re(`^(?:he|she) \\w+(?:ed|s)\\b.* \\S`),
  re(`^(?:(?:his|her|their|the) )?${KIN} ${VERB} \\S`), re(`^(?:his|her|their|the) (?:[\\w-]+ ){1,4}${VERB} \\S`),
  re("^(?:i|we) (?:(?:already|also|just) )?(?:stopped|started|told|gave|spoke|talked|discussed|increased|decreased|changed|switched|asked|explained|advised|recommended|counsel+ed)\\b \\S"),
  re(`^(?:${P} )?(?:(?:also|now|very|severely|highly) )*(?:al+erg?ic to|allergic:|intoleran(?:t|ce) (?:of|to)|sensitiv(?:e|ity) to|anaphyla(?:xis|ctic) to|(?:(?:new|known|severe|bad|drug) )*allergy (?:to\\b|,|:)):? ?\\S`),
  re("^(?:(?:new|known|severe|bad|drug) )*allergy[,:] ?\\S"), re("^new (?:drug )?allergy [a-z]"), re("^(?:drug )?allergies ?: ?\\S"), re("^has an? (?:[\\w-]+ ){1,2}allergy$"),
  re("^(?!(?:any|other|no|food|drug|what|which|all|is|not)\\b)[\\w-]+(?: (?:and )?[\\w-]+)? allergic$"), re("^(?:nkd?a\\b|no known (?:drug )?allerg(?:y|ies)\\b|no (?:drug )?allergies\\b)"), re("^(?:pmh|past medical history)(?: of| is|:|,)? \\S"),
  re("^(?!(?:any|other|what|which|his|her|their|the|eye|seasonal)\\b)(?:[\\w-]+ ){1,3}allerg(?:y|ies)(?: per |[,;:(]|:| -) ?\\S"), re("^(?!(?:any|other|what|which|his|her|their|the|no|eye|drug|food|seasonal)\\b)[\\w-]+(?:, [\\w-]+)* and [\\w-]+ allergies$"), re("^no (?:[\\w-]+ ){1,4}allergy$"),
  re("^(?:(?:his|her|the) )?(?:only |drug )?allerg(?:y|ies)(?: list:| is| are| includes?) \\S"), re("^[\\w-]+ (?:is |was |became )?(?:also )?allergic to \\S"), re("^[\\w-]+(?: (?:- |\\()|: )(?:anaphylaxis|hives|rash|swelling)\\)?$"),
  re("^(?:unable to|could(?: not|n't)|can(?:not| not|'t)|does(?: not|n't)|did(?: not|n't)) tolerate \\S"), re("^(?:(?:newly |just )?diagnosed with|new diagnosis of|started (?:on )?dialysis|on dialysis|never had|outgrew) ?\\S"), re("^(?:(?:lids?|eyes?|face|throat|lips?) )(?:swelled|swelling|swollen|closed) (?:up |shut )?(?:with|from|after) \\S"),
  re("^(?:denies|denied|no longer|not (?:taking|using|on|allergic)|only (?:uses|takes|using|taking)) \\S"),
  re("^[\\w-]+(?: [\\w-]+)? (?:makes|made|gives|gave|causes|caused|breaks|burns|burned|stings|stung|bothers|bothered|irritates|irritated|upsets) (?:him|her|his|them|their|an?|redness|itching|hives)\\b"),
];
const NOTE = "^(?:please )?(?:note|record|write down|put down|put in|add|enter|document)";
const LIST = [re(`${NOTE} (?:an? |the |her |his |their )?(?:new )?(?:drug )?allergy(?: to|,|:| for|) ?\\S`), re(`${NOTE} an? (?:new )?(?:[\\w-]+ ){1,2}allergy$`), re("^(?:please )?(?:note|record|mark|list|enter|add) .+ as an? (?:new |drug )?allergy$"),
  re("^(?:please )?(?:put|add|enter|note|record|write) .+ (?:to|on|onto|in) (?:the |her |his |their )?(?:allergy list|allergies|list of allergies|problem list|problems|list of problems)$")];
const MAYBE = re("^(?:(?:new|known|severe|bad) )*(?!(?:any|other|no|food|drug|all|the|her|his|their|eye|seasonal|family|more|which|what)\\b)[a-z][\\w-]+(?: (?!and\\b|or\\b)[a-z][\\w-]+)? allergy$");
const EYES = "(?:,? (?:in |for )?(?:the )?(right|left|both)(?: eyes?)?|,? (od|os|ou|o\\.d\\.|o\\.s\\.|o\\.u\\.))", N = "\\d{1,2}(?: ?(?:mm ?hg|or (?:less|lower|below)))?";
const TARGET = [re(`^(?:please )?(?:(?:set|make|change|lower|raise|put|new) )?(?:(?:the|his|her|their|new) )*(?:target|goal)(?: (?:eye )?pressure| iop)?${EYES}?(?: (?:is|to|of|at|now)|:|,)* ?${N}${EYES}?$`),
  re(`^(?:please )?(?:(?:the|his|her|their|new) )*(?:target|goal)(?: (?:eye )?pressures?| iop)?(?: (?:is|to|of|at|are)|:|,)* ?${N}${EYES},?(?: and)? ${N}${EYES}$`),
  re(`^(?:please )?(?:set|change|lower|raise) (?:(?:the|his|her|their|a|new) )*target(?: (?:eye )?pressure| iop)?${EYES}?$`)];
// asked, whatever follows: also without its question mark ("has she had a laser", "he is allergic to sulfa, right"), and a thing that is only named ("the drop he was allergic to")
const ASKED = [/\?\s*$/, /^(?:and |so |ok(?:ay)? )?(?:(?:is|are|was|were|does|do|did|has|have|had|can|could)(?:n't)? (?:he|she|they|it|there|the|this|that|my|our|his|her|their|patient|pt|any\w*|we|i|you|mrs?|ms|dr)|should|would|will|may|any|what|whats|which|when|where|who|whom|whos|whose|why|how|if|whether|show|list(?!.* as an? )|open|close|find|look|search|check|compare|tell|give|pull|bring|summarize|catch|read|repeat|i (?:want|need)|we (?:want|need))\b/i,
  /\b(?:which(?! (?:gave|gives?|caused?|causes|made|makes)\b)|what|whats|whose|whom|how (?:many|much|often|long|old))\b/i, /\b(?:when|why|where|who|how|last)\W*$/i, /\b(?:or not|yes or no|(?:is|does|has|do|have|are|did|was)n'?t (?:he|she|they|it)|correct|huh)\W*$/i, /,\s*right\W*$|allerg.*\bright\W*$/i,
  /^(?:the |a |that |his |her )?(?:eye )?(?:drops?|drugs?|medicines?|medications?|pills?|antibiotics?) (?:that|which|he|she|they|we)\b/i];
// Words an allergy or one of the diseases that count is told with. A sentence that holds one, in whatever wording, is looked up by the server too, so that it never ends as a mere search.
const HINT = /al+erg|react(?:s|ed|ion)|hives|rash|anaphyl|tolerat|swell|swollen|broke out|throat|asthma|copd|emphysema|bronchitis|airway|\bheart|bradycard|sinus|\bchf|kidney|renal|dialysis|\bckd|\besrd|liver|cirrhosis|myasthenia|addison|adrenal/i;
const OF_THEM = /^(?!(?:last|first|the|notes?|visits?|any|all|every)\b).*\b(?:he|she|hes|shes|(?:the |this |our )?(?:patient|pt))(?:'s)? \w|^(?:his|her) (?:throat|face|lips?|tongue) \w+|^(?:has|is|did(?: not|n't)|does(?: not|n't)|could(?: not|n't)|can(?: not|not|'t)|unable|reports?|states|mark|put|add|list|record) \w/i;
// never a question without its mark: "That was the patient before.", "If he has asthma we cannot use timolol."
const SAID = /^(?:(?:oh|no|wait|sorry|actually),? )*(?:(?:that|this|it|those|these|they)(?:'s| was| is| were| are)|(?:if|unless|when(?:ever)?|once|until) (?:he|she|they|it|the|his|her|we)|not sure|unsure)\b[^?]*$/i;
const asks = (s: string) => !SAID.test(s) && ASKED.some((r) => r.test(s));

const flat = (s: string) => s.replace(/\u2019/g, "'").replace(/\s+/g, " ").trim(), core = (s: string) => flat(s).replace(/^(?:(?:oh|ok(?:ay)?|by the way|also|and|fyi|so|well|(?:it )?(?:turns out|looks like|seems)(?: that)?|(?:please )?(?:document|make a note|note down|write down|don't forget|be aware)(?: that)?|careful|remember|heads up|just so you know|keep in mind(?: that)?|note that|please note(?: that)?)[,:]? )+/i, "").replace(/[\s.!]+$/, "").replace(/,? please$/i, "");
const line = (s: string) => `${s[0].toUpperCase()}${s.slice(1)}.`, whole = (s: string) => line(flat(s).replace(/[\s.!]+$/, ""));      // word for word, also "By the way": the line finds its sentence in the text again
/** One sentence. null: not surely told. */
export function fact(sentence: string): Fact | null {
  const s = core(sentence); if (!s || /[\ue000-\uf8ff]/.test(s) || asks(flat(sentence))) return null;
  const t = TARGET.map((r) => s.match(r)).find(Boolean);
  if (t) return { kind: "target", say: line(s), eye: t.slice(1).some((x) => /^(?:left|o\.?s\.?)$/i.test(x ?? "")) ? "OS" : "OD" };
  if (LIST.some((r) => r.test(s) || r.test(flat(sentence).replace(/[\s.!]+$/, "").replace(/,? please$/i, "")))) return { kind: "list", say: whole(sentence) };
  if (questions(`Chart, ${s}`).length) return null;      // a wording the page answers itself
  return SAYS.some((r) => r.test(s)) || (HINT.test(s) && OF_THEM.test(s) && !SAID.test(s)) ? { kind: "says", say: whole(sentence) } : MAYBE.test(s) || (HINT.test(s) && /\w, \w|\w \S+ \w/.test(s)) ? { kind: "maybe", say: whole(sentence) } : null;
}
const BACK = /^(?:(?:no|oh|sorry|wait|actually),? )*(?:never ?mind(?: that| it)?|(?:cancel|scratch|undo|forget|strike|delete) (?:it|that)|stop(?: it| that)?)[\s.!]*$/i;
/** What of a text is told, and what is left of it. All that is told in one go is ONE statement, in order, with whatever stands around the facts ("His wife is in the room. She is allergic to
 *  latex.", "Allergic to sulfa. Sorry, penicillin."): only questions (`alone`) are left out, and a target. `refused` = words the page answers with "cannot": beside a fact they belong to it
 *  ("... Do not dilate."). `said` = the text without what is left (the words as they came). `off`: taken back in the same breath. "Latex allergy" alone may be a question, so it is told AND left.
 *  `plain`: what is left holds more than questions, so nothing may be left out of a dictation. */
export function facts(text: string, alone: (s: string) => boolean, refused: (s: string) => boolean = () => false): { told: Fact[]; rest: string; said: string; off?: boolean; plain?: boolean } {
  const parts = text.split("\n").flatMap(sentences).map((p) => ({ raw: p.raw.trim(), known: null as Fact | null, out: false, no: false })).filter((p) => p.raw);
  for (const p of parts) {
    p.known = fact(p.raw); if (p.known?.kind === "list" || p.known?.kind === "target" || (p === parts.at(-1) && BACK.test(p.raw))) continue;
    if (asks(flat(p.raw)) || (!SAID.test(flat(p.raw)) && alone(p.raw))) { p.known = null; p.out = true; } else if (refused(p.raw) && !(p.known?.kind === "says" && HINT.test(p.raw))) { p.known = null; p.no = true; }
  }
  const targets = parts.flatMap((p) => (p.known?.kind === "target" ? [p.known] : [])), sure = parts.some((p) => p.known?.kind === "says" || p.known?.kind === "list"), words = (of: typeof parts) => of.map((p) => p.raw).join(" ");
  if ((sure || targets.length) && BACK.test(parts.at(-1)!.raw)) return { told: [], rest: words(parts.filter((p) => p.out)), said: words(parts.filter((p) => !p.out)), off: true };
  if (!sure) return { told: [...targets, ...parts.flatMap((p) => (p.known?.kind === "maybe" ? [p.known] : []))], rest: words(parts.filter((p) => p.known?.kind !== "target")), said: words(parts.filter((p) => p.known?.kind === "target")), plain: parts.some((p) => !p.out && p.known?.kind !== "target") };
  const one = parts.filter((p) => !p.out && p.known?.kind !== "target"), say = one.map((p, i) => (p.known && (i === 0 || one.length === 1) ? p.known.say : /[.!]$/.test(p.raw) ? p.raw : `${p.raw}.`)).join(" ");
  return { told: [{ kind: one.every((p) => p.known?.kind === "list") ? "list" : "says", say, also: one.filter((p) => !p.known).map((p) => p.raw) }, ...targets], rest: words(parts.filter((p) => p.out)), said: words(parts.filter((p) => !p.out)) };
}
/** An allergy or a disease told beside an instruction ("She is allergic to penicillin. Return in 4 weeks."): it does not wait for the press of the instruction. Null: none, or nothing else is said. */
export function beside(text: string): { told: Fact; rest: string } | null {
  const parts = text.split("\n").flatMap(sentences).map((p) => ({ raw: p.raw.trim(), known: fact(p.raw) })).filter((p) => p.raw), mine = parts.filter((p) => (p.known?.kind === "says" || p.known?.kind === "list") && HINT.test(p.raw));
  return mine.length && mine.length < parts.length ? { told: { kind: "says", say: mine.map((p) => p.known!.say).join(" ") }, rest: parts.filter((p) => !mine.includes(p)).map((p) => p.raw).join(" ") } : null;
}
/** Words beside a fact that somebody has to file: an instruction, or something about an eye. */
const FILE = /\b(?:order|refer|start|stop|switch|change|refill|return|recheck|schedule|book|continue|give|avoid|hold|prescribe|repeat|increase|decrease|call|letter|dilate|both eyes|(?:right|left) (?:eye|lids?|cornea|lens|cataract|macula|disc)|o[dsu])\b/i;
export const toFile = (s: string) => FILE.test(s);
/** The same in one sentence: "He is allergic to sulfa, order an OCT both eyes." */
export const alsoFiles = (say: string) => sentences(say).some((p) => { const m = /(?:,|;| and| so| please)\s+(.*)$/i.exec(p.raw); return !!m && FILE.test(m[1]); });
/** Is this statement about an allergy? Then the page says that the drug checks read none in it. */
export const ofAllergy = (s: string) => /al+erg|intoleran|anaphyl|tolerate|react(?:s|ed|ion)/i.test(s);
