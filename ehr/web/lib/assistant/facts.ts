// A fact about the patient told to the assistant: "He is allergic to brimonidine.", "She stopped the drops herself." It is no question, so it is never answered with a search.
// This file only says which sentences are told and not asked; what they do is in useFacts.ts, and what counts in the drug checks is the server's word (backend/app/told_facts.py).
// When in doubt a sentence is a question, as before.
import { questions } from "./ask.ts";
import { sentences } from "./press.ts";

export type Kind = /** a statement */ "says" | /** "Put sulfa on the allergy list." */ "list" | /** "Latex allergy": a question or a fact, so it is looked up AND offered */ "maybe" | /** "Target 18" */ "target";
export type Fact = { kind: Kind; say: string; /** what stands in the same words and is no allergy or disease: somebody may have to file it */ also?: string[]; /** it counts, but which entry it is, is not sure */ loose?: boolean; eye?: "OD" | "OS" };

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
  re("^(?:unable to|could(?: not|n't)|can(?:not| not|'t)|does(?: not|n't)|did(?: not|n't)) (?:tolerate|take) \\S"), re("^(?:(?:newly |just )?diagnosed with|new diagnosis of|started (?:on )?dialysis|on dialysis|never had|outgrew) ?\\S"), re("^(?:(?:lids?|eyes?|face|throat|lips?) )(?:swelled|swelling|swollen|closed) (?:up |shut )?(?:with|from|after) \\S"),
  re("^(?:denies|denied|no longer|not (?:taking|using|on|allergic)|only (?:uses|takes|using|taking)) \\S"),
  re("^[\\w-]+(?: [\\w-]+)? (?:makes|made|gives|gave|causes|caused|breaks|burns|burned|stings|stung|bothers|bothered|irritates|irritated|upsets) (?:him|her|his|them|their|an?|redness|itching|hives)\\b"),
];
const NOTE = "^(?:please )?(?:note|record|write down|put down|put in|add|enter|document)";
const LIST = [re(`${NOTE} (?:an? |the |her |his |their )?(?:new )?(?:drug )?allergy(?: to|,|:| for|) ?\\S`), re(`${NOTE} an? (?:new )?(?:[\\w-]+ ){1,2}allergy$`), re("^(?:please )?(?:note|record|mark|list|enter|add) .+ as an? (?:new |drug )?allergy$"),
  re("^(?:please )?(?:put|add|enter|note|record|write) .+ (?:to|on|onto|in) (?:the |her |his |their )?(?:allergy list|allergies|list of allergies|problem list|problems|list of problems)$"),
  // the medication list: compared with it, and changed by a press only (backend/app/told_meds.py)
  re("^(?:please )?(?:put|add|enter|note|record|write) .+ (?:to|on|onto|in) (?:(?:the|her|his|their) (?:med(?:ication|icine)?s?|drug) list|(?:her|his|their) (?:list|med(?:ication|icine)?s)|list of med(?:ication|icine)s)$"),
  re("^(?:please )?(?:take|remove|delete|drop) .+ (?:off|from) (?:(?:the|her|his|their) (?:med(?:ication|icine)?s?|drug) list|(?:her|his|their) (?:list|med(?:ication|icine)?s)|list of med(?:ication|icine)s)$")];
const MAYBE = re("^(?:(?:new|known|severe|bad) )*(?!(?:any|other|no|food|drug|all|the|her|his|their|eye|seasonal|family|more|which|what)\\b)[a-z][\\w-]+(?: (?!and\\b|or\\b)[a-z][\\w-]+)? allergy$");
const EYES = "(?:,? (?:in |for )?(?:the )?(right|left|both)(?: eyes?)?|,? (od|os|ou|o\\.d\\.|o\\.s\\.|o\\.u\\.))", N = "\\d{1,2}(?: ?(?:mm ?hg|or (?:less|lower|below)))?";
const TARGET = [re(`^(?:please )?(?:(?:set|make|change|lower|raise|put|new) )?(?:(?:the|his|her|their|new) )*(?:target|goal)(?: (?:eye )?pressure| iop)?${EYES}?(?: (?:is|to|of|at|now)|:|,)* ?${N}${EYES}?$`),
  re(`^(?:please )?(?:(?:the|his|her|their|new) )*(?:target|goal)(?: (?:eye )?pressures?| iop)?(?: (?:is|to|of|at|are)|:|,)* ?${N}${EYES},?(?: and)? ${N}${EYES}$`),
  re(`^(?:please )?(?:set|change|lower|raise) (?:(?:the|his|her|their|a|new) )*target(?: (?:eye )?pressure| iop)?${EYES}?$`)];
// asked, whatever follows: also without its question mark ("has she had a laser", "he is allergic to sulfa, right"), and a thing that is only named ("the drop he was allergic to")
// "Is Nora allergic to sulfa", "Has asthma been ruled out" are asked; "Has asthma for years", "Has a corneal ulcer left eye", "Was ruled out last year" are told: closed forms of what is ASKED, all else is told,
// because a finding or a correction taken for a question would be lost. The same rule as _OPENS in backend/app/told_facts.py: change both.
const NO_SUBJECT = "(?!\\w+ly |(?:on|in|at|off|an?|not|no|never|now|also|still|always|long|just|otherwise|already|since|very|really|quite|so|known|allergic|only|barely|hardly|both|and|but) )", GO_ON = "(?:(?!(?:and|but|that|which|who|or)\\b)[\\w'-]+ ){1,3}";
const AND = "^(?:(?:and|so|ok(?:ay)?) )?", OPENS = [
  re(`${AND}(?:is|are|was|were|does|do|did|has|have|had|can|could)(?:n'?t| not)? (?:he|she|they|it|there|we|you|i|any\\w*|this|that|(?:the )?(?:patient|pt)|(?:mrs?|ms|miss|dr)\\.? (?!(?:and|in|with|both|or|on|for|since)\\b)[a-z]+)\\b(?<!had it(?= (?:as|when|for|in|before|once|until|years?)\\b))`),
  re(`${AND}(?:is|are|was|were|does|do|did|can|could) (?:the|his|her|their|my) (?:[\\w'-]+ )+\\w`), re(`${AND}(?:has|have|had) (?:the|his|her|their) (?:[\\w'-]+ ){1,3}(?:been|gone|improved|changed|ever|had|got|come|risen|dropped|progressed|worsened)\\b`),
  re(`${AND}(?:does|do|did) (?!(?:not|well|fine|poorly|ok|okay|better|great|have|has|use|take|smoke|drive|drink|report|wear|get|feel|deny|react|break|wheeze|develop|swell|itch|burn|sting|tolerate|complain|say|want|need|come|go|see|notice|stop|start|miss|try)\\b)\\w`),
  re(`${AND}(?:is|are|was|were) ${NO_SUBJECT}${GO_ON}(?:been|on (?:the|her|his|file)|safe|ok|okay|listed|charted|documented|recorded|contraindicated|allowed|a (?:problem|concern|risk|side effect)|bad for|ever)\\b`),
  re(`${AND}(?:has|have|had) ${NO_SUBJECT}${GO_ON}(?:been|ever|on (?:(?:the|her|his) (?:\\w+ )?(?:list|chart)))\\b`),
  re(`${AND}(?:is|was) ${NO_SUBJECT}[\\w'-]+ (?:allergic|intolerant|asthmatic|diabetic|pregnant|taking|using)\\b`), re(`${AND}(?:can|could) ${NO_SUBJECT}[\\w'-]+ (?:cause|be|trigger|make|hurt|worsen|give|have|take|use|get)\\b`),
  /^(?:(?:[Aa]nd|[Ss]o|[Oo]k(?:ay)?) )?(?:[Ii]s|[Aa]re|[Cc]an|[Cc]ould) (?!(?:Allergic|Asthmatic|Diabetic|On|Not|Now|Also|Known)\b)[A-Z][a-z]+ \w/, /^(?:(?:[Aa]nd|[Ss]o|[Oo]k(?:ay)?) )?(?:[Hh]as|[Hh]ad|[Ww]as) [A-Z][a-z]+ (?:been|had|ever|got|any|taken|used|tried|asthma|copd|COPD|glaucoma|diabetes|allergic|seen|diagnosed)\b/];
// several patients are meant ("Everyone allergic to brimonidine"): never a fact about this one. The same words in _asks.
const MANY = /^(?:(?:all|any|my|our|the|of|other|every) )*(?:everyone|everybody|anyone|anybody|patients (?:allergic|with|without|on|who|that|taking|in|over|under|above|below|not|still|due|having|seen|whose))\b/i;
const ASKED = [/\?\s*$/, MANY, ...OPENS, /^(?:and |so |ok(?:ay)? )?(?:should|would|will|may|any|what|whats|which|when|where|who|whom|whos|whose|why|how|if|whether|show|list(?!.* as an? )|open|close|find|look|search|check|compare|tell|give|pull|bring|summarize|catch|read|repeat|i (?:want|need)|we (?:want|need))\b/i,
  /\b(?:which(?! (?:gave|gives?|caused?|causes|made|makes)\b)|what|whats|whose|whom|how (?:many|much|often|long|old))\b/i, /\b(?:when|why|where|who|how|last)\W*$/i, /\b(?:or not|yes or no|(?:is|does|has|do|have|are|did|was)n'?t (?:he|she|they|it)|correct|huh)\W*$/i, /,\s*right\W*$|allerg.*\bright\W*$/i,
  /^(?:the |a |that |his |her )?(?:eye )?(?:drops?|drugs?|medicines?|medications?|pills?|antibiotics?) (?:that|which|he|she|they|we)\b/i];
// Words an allergy or one of the diseases that count is told with. A sentence that holds one, in whatever wording, is looked up by the server too, so that it never ends as a mere search.
const HINT = /al+erg|can(?:not| not|'?t) take|react(?:s|ed|ion)|hives|rash|anaphyl|tolerat|swell|swollen|broke out|throat|asthma|copd|emphysema|bronchitis|airway|\bheart|bradycard|sinus|\bchf|kidney|renal|dialysis|\bckd|\besrd|liver|cirrhosis|myasthenia|addison|adrenal|intoleran|sensitiv|stevens|\bsjs\b|blister|angioedema/i;
const OF_THEM = /^(?!(?:last|first|the|notes?|visits?|any|all|every)\b).*\b(?:he|she|hes|shes|(?:the |this |our )?(?:patient|pt))(?:'s)? \w|^(?:his|her) (?:throat|face|lips?|tongue) \w+|^(?:has|had|is|did(?: not|n't)|does(?: not|n't)|could(?: not|n't)|can(?: not|not|'t)|unable|reports?|states|mark|put|add|list|record) \w/i;
// never a question without its mark: "That was the patient before.", "If he has asthma we cannot use timolol."
const SAID = /^(?:(?:oh|no|wait|sorry|actually),? )*(?:(?:that|this|it|those|these|they)(?:'s| was| is| were| are)|(?:if|unless|when(?:ever)?|once|until) (?:he|she|they|it|the|his|her|we)|not sure|unsure|may (?:be|have)|who knows|what am i saying|did i say)\b[^?]*$/i;
const asks = (s: string) => !SAID.test(s) && ASKED.some((r) => r.test(s));

const flat = (s: string) => s.replace(/\u2019/g, "'").replace(/\s+/g, " ").trim(), core = (s: string) => flat(s).replace(/^(?:(?:oh|ok(?:ay)?|by the way|also|and|fyi|so|well|(?:it )?(?:turns out|looks like|seems)(?: that)?|(?:please )?(?:document|make a note|note down|write down|don't forget|be aware)(?: that)?|careful|remember|heads up|just so you know|keep in mind(?: that)?|note that|please note(?: that)?)[,:]? )+/i, "").replace(/[\s.!]+$/, "").replace(/,? please$/i, "");
const line = (s: string) => `${s[0].toUpperCase()}${s.slice(1)}.`, whole = (s: string) => line(flat(s).replace(/[\s.!]+$/, ""));      // word for word, also "By the way": the line finds its sentence in the text again
/** Surely a question to the record, and no order or finding that begins like one ("Open globe left eye.", "Check the pressure in a week."). */
const surely = (s: string) => /\?\s*$|^(?:and |so |ok(?:ay)? )?(?:any|what|whats|which|when|where|who|whom|whos|whose|why|how)\b/i.test(s) || MANY.test(s) || OPENS.some((r) => r.test(s));
/** Beside a fact, but only to go on talking or about the fact itself: nobody has to file it. */
const TALK = /^\W*(?:(?:ok(?:ay)?|yes|yeah|yep|no|right|good|all right|alright|thanks?|thank you|sorry|wait|never ?mind|not sure|(?:(?:bad|severe|mild|itchy|skin) )?(?:hives|rash|swelling|anaphylaxis))\W*)+$/i;
/** An allergy or a disease is counted; a sentence that names a part of the eye, a side or a number may be today's finding too ("Swollen disc left eye."): then it is offered for the note as well. */
const EXAM = /\b(?:right|left|both|od|os|ou|lids?|eyelids?|forehead|discs?|nerves?|cornea\w*|conjunctiv\w*|chamber|papill\w*|follic\w*|macula\w*|retin\w*|iris|lens|cells?|flare|edema|o'clock)\b|\d ?\+/i;
/** Only what the drug did: "it gave her red eyes", "both eyes swollen". */
const DID = /^(?:(?:it|which|that|he|she|with|gets?|got|gave|gives?|makes?|made|caused?|causes|him|her|his|the|an?|bad|severe|mild|both|red|itchy|puffy|swollen|swelled|watery|burning|itching|swelling|eyes?|lids?|eyelids?|lips?|face|and|of|in|rash|hives|are|were)\W*)+$/i;
export const FACTISH = /al+erg|asthma|copd|emphysema|bronchitis|airway disease|bradycard|sick sinus|\bchf|dialysis|\bckd|\besrd|cirrhosis|myasthenia|addison|adrenal|intoleran|anaphyl|hives|tolerat|stevens|\b(?:heart|kidney|renal|liver) (?:failure|disease|block)/i;
const toFile = (s: string) => !TALK.test(s) && !(DID.test(s) && !/\b(?:eye)?(?:lid|eye)s?\b/i.test(s)) && (!FACTISH.test(s) || (EXAM.test(s) && !/al+ergic to|allerg(?:y|ies) (?:to|:)|\b(?:has|had|have) .*(?:reaction|allergy) to/i.test(s)));
/** One sentence. null: not surely told. */
export function fact(sentence: string): Fact | null {
  const s = core(sentence); if (!s || /[\ue000-\uf8ff]/.test(s) || asks(flat(sentence))) return null;
  const t = TARGET.map((r) => s.match(r)).find(Boolean);
  if (t) return { kind: "target", say: line(s), eye: t.slice(1).some((x) => /^(?:left|o\.?s\.?)$/i.test(x ?? "")) ? "OS" : "OD" };
  if (LIST.some((r) => r.test(s) || r.test(flat(sentence).replace(/[\s.!]+$/, "").replace(/,? please$/i, "")))) return { kind: "list", say: whole(sentence) };
  if (questions(`Chart, ${s}`).length) return null;      // a wording the page answers itself
  return SAYS.some((r) => r.test(s)) || (HINT.test(s) && OF_THEM.test(s) && !SAID.test(s)) ? { kind: "says", say: whole(sentence) } : MAYBE.test(s) || (HINT.test(s) && /\w, \w|\w \S+ \w/.test(s)) || /^(?:has|had|is|was|takes|uses) \S/i.test(s) ? { kind: "maybe", say: whole(sentence) } : null;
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
  return { told: [{ kind: one.every((p) => p.known?.kind === "list") ? "list" : "says", say, also: one.filter((p) => toFile(p.raw)).map((p) => p.raw) }, ...targets], rest: words(parts.filter((p) => p.out)), said: words(parts.filter((p) => !p.out)), plain: parts.some((p) => p.out && !surely(flat(p.raw)) && !(alone(p.raw) && /\s/.test(p.raw))) };
}
/** An allergy or a disease told beside an instruction ("She is allergic to penicillin. Return in 4 weeks."): it does not wait for the press of the instruction. Whatever stands around the fact and is no
 *  instruction (`order`) goes with it, because it may take the fact back ("Sorry, penicillin."). `loose`: words said around the instruction may do so too, so nothing is offered for the list.
 *  "Remember she is allergic to sulfa." is told, and kept for the next visit as well. Null: no fact. */
export function beside(text: string, order: (s: string) => boolean): { told: Fact; rest: string } | null {
  const parts = text.split("\n").flatMap(sentences).map((p) => p.raw.trim()).filter(Boolean).map((raw) => { const k = fact(raw), is = (k?.kind === "says" || k?.kind === "list") && HINT.test(raw), kept = is && REMEMBER.test(raw); return { raw, is, kept, asked: asks(flat(raw)), order: order(raw) && !kept, mine: false }; });
  if (!parts.some((p) => p.is && !p.order)) return null;
  for (let i = 0, begun = true; i < parts.length; i++) { const p = parts[i]; if (p.order) { begun = false; continue; } if (p.is) begun = true; p.mine = begun && !p.asked; }
  const mine = parts.filter((p) => p.mine), dot = (s: string) => (/[.!]$/.test(s) ? s : `${s}.`);
  return { told: { kind: "says", say: mine.map((p, i) => (i ? dot(p.raw) : whole(p.raw))).join(" "), also: mine.filter((p) => toFile(p.raw)).map((p) => p.raw), loose: parts.some((p) => !p.mine && !p.order && !p.asked) }, rest: parts.filter((p) => !p.mine || p.kept).map((p) => p.raw).join(" ") };
}
const REMEMBER = /^(?:please )?(?:remember|don't forget|keep in mind)\b/i;
/** More than the fact stands in the same sentence: "He is allergic to sulfa, order an OCT both eyes." */
export const alsoFiles = (say: string) => sentences(say).some((p) => p.raw.split(/(?:,|;| -| and| so| but| then| please)\s+|\s+(?=with \d)/i).slice(1).some((x) => /\S \S/.test(x) && !TALK.test(x)
  && (EXAM.test(x) ? !DID.test(x) : !HINT.test(x) && (!/^(?:since|for|about|last|it|which|that|as|when|he gets|she gets|with|years?|or)\b/i.test(x) || /\b(?:use|order|start|refer|pressure|iop|vision)\b/i.test(x)))));
/** Is this statement about an allergy? Then the page says that the drug checks read none in it. */
export const ofAllergy = (s: string) => /al+erg|intoleran|anaphyl|tolerate|react(?:s|ed|ion)/i.test(s);

// ---- taken back by a whole known sentence about the same thing -----------------------------------------------------------------------------------------------------------------------
const FIRST = "^(?:(?:no|oh|oops|sorry|wait|actually|correction|my mistake|i was wrong|i misspoke),? )*", TAIL = "(?: (?:any ?more|after all|actually|at all|though))*$", WHAT = "(?:an? |any |the |his |her )?(?:allergy to )?([a-z][\\w' /-]{2,40}?)", ONLY = "(?: (?:allergy|allergies|sensitivity|intolerance))?";
const ONE = P.replace("they|", "");      // "They have no asthma." is said of a family
const DENIED = [re(`${FIRST}(?:${ONE}(?:'s| is| are| was) (?:really |actually )?(?:not|no longer|never)|${ONE} (?:isn't|wasn't|aren't)|not|no longer) (?:really |actually )?(?:al+ergic|intolerant) to ${WHAT}${TAIL}`),
  re(`${FIRST}${ONE} (?:(?:really |actually )?(?:has|have|had)(?: got)? no|(?:really |actually )?(?:does|do|did)(?:n't| not) (?:really |actually )?have|never had|no longer has|hasn't got) ${WHAT}${ONLY}${TAIL}`),
  re(`${FIRST}(?:there is |there's )?no (?:allergy to ${WHAT}|${WHAT} allergy)${TAIL}`)];
const LISTS = "(?:the |his |her |their )?(?:(?:allergy|problem|allergies|problems) list|list of (?:allergies|problems)|allergies|problems|lists?|chart)";
const ASKS_OFF = [re(`${FIRST}(?:please )?(?:remove|take|delete|strike|cross|drop) ${WHAT}${ONLY} (?:off|from|off of|out of) ${LISTS}$`), re(`${FIRST}(?:please )?(?:remove|delete|take off|take back|strike) ${WHAT} allergy$`)];
const WRONG = re(`${FIRST}(?:(?:(?:that|this|it)(?:'s| was| is)|that) (?:all )?(?:wrong|a mistake|my mistake|not (?:right|true|correct)|incorrect|an? (?:error|slip))|take (?:that|it) back|i was wrong|i misspoke|never ?mind(?: that| it)?)$`);
export type Off = /** "that was wrong": the last thing that was told */ { last: true } | { last?: false; /** "sulfa", as it was said */ what: string; /** "remove it from the list": an order about the list, and nothing else */ list: boolean };
/** the other diseases the drug checks listen for (said_risks.py), and the usual misspellings */
const ILLNESS = /\basth?e?ma\b|narrow|angle|uveitis|iritis|endophthalmitis|infect|herpe|keratitis|ulcer|pregnan|(?:heart|kidney|renal|liver)|diabet|cancer/i;
/** null: no such sentence. Words never take anything off a list of the chart: useFacts.ts shows the entry and the button. */
export function takesBack(text: string): Off | null {
  const s = flat(text).replace(/[\s.!]+$/, "").replace(/,? please$/i, ""), t = s.replace(/^((?:(?:no|oh|oops|sorry|wait|actually|correction|my mistake)[.,]? )+)/i, (x) => x.replace(/\./g, ",")); if (!s || /[?\ue000-\uf8ff]/.test(s)) return null;      // "Sorry. He has no asthma."
  if (WRONG.test(t)) return { last: true };
  const said = (rs: RegExp[]) => rs.map((r) => t.match(r)?.slice(1).find(Boolean)).find(Boolean), what = said(ASKS_OFF) ?? said(DENIED);
  // "Take timolol off the list" and "he has no timolol any more" are about the bottle: a drug is meant as an allergy only where the sentence says so
  return !what || /\b(?:and|or|but)\b|,/i.test(what) || !/al+erg|intoleran|sensitivity|problem/i.test(t) && !FACTISH.test(what) && !ILLNESS.test(what) ? null : { what: what.trim(), list: !!said(ASKS_OFF) };
}
/** a whole word of the text */
export const holds = (text: string, what: string) => new RegExp(`(?<![\\w-])${what.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\w-])`, "i").test(text);
// ---- is a denial about the very thing that was told, and is it all that was told? "Bactrim gave her a rash" is not taken back by "She has no rash", nor "allergic to sulfa but tolerates penicillin" by "not allergic to penicillin"
const SMALL = /\b(?:he|she|the|this|my|our|patient|pt|is|was|has|had|have|got|also|an?|al+ergic|allerg(?:y|ies)|intoleran(?:t|ce)|sensitiv(?:e|ity)|to|known|severe|bad|mild|history|of|very|drugs?|medicines?|medications?|(?:mr|mrs|ms|miss)\.? [\w-]+)\b/gi;
const DID_IT = /\b(?:it|gave|gives|causes?|caused|from|him|her|with|hives|rash(?:es)?|anaphyla\w+|swelling|itch(?:ing|y)?|redness|nausea|vomiting|burning|stinging|wheezing|angioedema)\b/gi;
export const readAs = (read: string) => { const m = /^(.*?)(?: \(written (.*?)(, please check)?\))?$/.exec(read)!; return { is: m[1].toLowerCase(), was: m[2]?.toLowerCase(), guess: !!m[3] }; };
/** "it": this and nothing else. "more": this, and something else beside it. */
export function aboutIt(t: { say: string; reads: string[]; unread: string[] }, what: string): "it" | "more" | null {
  const w = what.toLowerCase(), reads = t.reads.map(readAs), hit = reads.filter((r) => r.is === w || r.was === w), left = (s: string, ...rx: RegExp[]) => /[a-z]/i.test(rx.reduce((x, r) => x.replace(r, " "), s)), word = (x: string) => new RegExp(`(?<![\\w-])${x.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\w-])`, "gi");
  if (hit.length && hit.every((r) => r.guess && r.was !== w)) return "more";      // "clomide" may be Alomide: "not allergic to Alomide" does not say that the other one is fine
  if (hit.length) return new Set(reads.map((r) => r.was ?? r.is)).size + t.unread.length === 1 && (reads.length === 1 || hit.length === reads.length) && !left(t.say, word(hit[0].is), word(hit[0].was ?? hit[0].is), SMALL, DID_IT) ? "it" : "more";
  // a disease is read by its group ("asthma or COPD"): the word itself must be all that the sentence says
  return reads.length === 1 && !t.unread.length && holds(t.say, what) && !/^(?:severe|mild|bad|known|history)\b/i.test(what) && !left(t.say, word(what), SMALL) ? "it" : null;
}
/** Do these texts speak of the same thing as a statement that was just taken back? */
export function stillSaid(t: { say: string; reads: string[] }, texts: string[]): boolean {
  const names = t.reads.flatMap((r) => { const n = readAs(r); return n.was ? [n.is, n.was] : [n.is]; }), said = names.some((n) => holds(t.say, n)) ? names : [...names, t.say.replace(SMALL, " ").replace(/[.!]/g, " ").trim().replace(/\s+/g, " ")].filter(Boolean);
  return texts.some((x) => said.some((n) => holds(x, n)));
}
