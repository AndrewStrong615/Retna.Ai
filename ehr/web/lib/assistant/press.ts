// "Ask by voice": the doctor presses, asks and pauses. No "chart" is needed, and nothing between the press and the pause is dictated (lib/useDictation.ts cuts it out).
// Two decisions, both pure (e2e/assistant_unit.mjs): when is the question over, and what in it was asked.
import { reminder } from "./remind.ts";
import { FPS, spoken } from "../speech/cut.ts";
import { EYE as TERMS } from "../speech/eyewords.ts";
import { bare, questions, type Ask, type Eye, type Found } from "./ask.ts";
import { PARTS } from "../speech/names.ts";

/** The longest question. Then it is cut in the quietest moment of the last seconds, never in the middle of a word. */
export const LONGEST = 25;
/** `lv` = loudness since the press. Over = something was said and then nothing for a moment (people stop to think: "What was the pressure ... before the laser?"); after a word or two the wait is longer. */
export function ended(lv: number[], faint: number): boolean {
  const said = spoken(lv, faint), quiet = (secs: number) => lv.length >= secs * FPS && spoken(lv, faint, Math.floor(lv.length - secs * FPS)) < 0.06;
  return said < 0.25 ? lv.length >= 7 * FPS : quiet(said < 0.8 ? 1.8 : 1.2) || lv.length >= LONGEST * FPS;
}

// Ordinary ways to ask for what the assistant has an answer of its own for. Only here: nothing asked by press can be a dictated sentence, so these need no "chart" and no exact wording of theirs.
const HER = "(?:her|him|them|this patient|the patient)", OPEN = "(?:open|outstanding|pending|overdue)", SHE = "(?:she|he|they|the patient|this patient)", LAST = "(?: last time| last visit| at the last visit)";
const HER_LAST = "(?:(?:the|her|his|their) )?(?:last|previous) (?:time|visit|exam)";
const SAME: [RegExp, string][] = [
  [new RegExp(`^(?:what (?:was|did) (?:(?:we|i) )?inject(?:ed)?|which injection did ${SHE} (?:get|have))(?: last| last time| last visit| at the last visit)?(,? (?:(?:in|into) )?(?:the )?(?:right|left|both) eyes?)?$`, "i"), "last injection$1"],
  [/^compare (?:(?:the|her|his) )?(?:last (?:two |2 )?)?(oct|visual field|field|photo)(?:s| scans)?(,? (?:(?:of|in|on|for) )?(?:the )?(?:right|left|both) eyes?)?$/i, "last $1$2"],
  [new RegExp(`^(?:what|which) (?:eye ?)?(?:drops?|medications?|medicines?|meds) (?:does ${SHE} (?:take|use)|(?:is|are) ${SHE} (?:taking|using))(?: now| currently| at the moment)?$`, "i"), "medications"],
  [new RegExp(`^(?:when was ${SHE} last (?:here|seen)|when did i last see ${SHE}|when did i last see (?:her|him|them)|what did (?:i|we) (?:do|decide|say|write|find)${LAST}|what happened${LAST})$`, "i"), "last visit"],
  [new RegExp(`^(?:compare (?:(?:today|this visit|her|him|them|it)(?:'s (?:visit|numbers))? )?(?:to|with|and) ${HER_LAST}|how does (?:today|this visit|it|this) compare (?:to|with) ${HER_LAST})$`, "i"), "what changed since the last visit"],
  [/^how thick (?:is|are) (?:(?:the|her|his|their) )?corneas?(?= |$)/i, "corneal thickness"], [new RegExp(`^what (?:did|does|has|have) ${SHE} react(?:ed)? to$`, "i"), "allergies"],
  [new RegExp(`^(?:what did (?:the |her |his |their )?(?:last |latest |previous )?(?:eye )?exam(?:ination)? show(?:${LAST})?|what did (?:i|we) (?:see|find) (?:on|at|in) (?:the |her |his )?(?:last )?(?:eye )?exam(?:${LAST})?|(?:what (?:were|are|was) )?(?:the |her |his )?(?:last |previous )(?:eye )?exam findings)$`, "i"), "last exam"],
  [new RegExp(`^(?:(?:are there |do i have |is there )?(?:any |the )?unread (?:scans?|images?|reports?|results?|tests?|pictures?)|(?:(?:are there |do i have |is there )(?:any |a )?|any )new (?:scans?|images?|reports?|results?|tests?|pictures?)|(?:any |are there (?:any )?|which |what )(?:scans?|images?|reports?|results?) (?:are )?(?:still )?(?:to (?:be )?read|unread|not read|waiting)|(?:do i have |is there )?(?:anything|something|scans?) to (?:read|review|sign)(?: for ${HER})?)(?: yet| today)?$`, "i"), "what is still open"],
  [new RegExp(`^(?:any (?:eye )?lasers?|what (?:treatments|lasers) (?:has|have) ${SHE} had)$`, "i"), "show treatments"],
  [new RegExp(`^(?:(?:what(?: is|(?:'|\u2019)s| was) (?:the |her |his |their |today(?:'|\u2019)?s )?|(?:the |her |his |their ))(?:reason for (?:the |this |her |his |today(?:'|\u2019)?s )?visit|chief complaint|complaint)(?: today)?|what is ${SHE} (?:here|coming in) for(?: today)?|what(?:'|\u2019)s ${SHE} (?:here|coming in) for(?: today)?|what are ${SHE} (?:here|coming in) for(?: today)?|what did the tech(?:nician)? (?:get|record|see)|(?:show me )?(?:the )?tech(?:nician)?(?:(?:'|\u2019)s)? (?:notes?|numbers|measurements|work ?up)|show me (?:the )?(?:work ?up|intake)(?: today)?|did ${SHE} get (?:the )?(?:dilating )?drops(?: yet| today)?)$`, "i"), "why is she here"],
  [new RegExp(`^(?:is (?:there )?(?:anything|something) (?:still )?missing (?:in|from) (?:my|the|this) (?:note|chart note|visit note)|what is (?:still )?missing (?:in|from) (?:my|the|this) note|is (?:my|the) note (?:complete|finished|done)|did i (?:forget|miss) (?:anything|something)(?: in (?:my|the) note)?)$`, "i"), "what is missing"],
  [/^what (?:did|does|do) (?:the |her |his |their )?(?:last |latest |most recent )?(oct|visual field|field|photo)(?:s| scans?| tests?)? (?:show|say|look like)(?: last time)?$/i, "last $1"],
  [new RegExp(`^(?:is (?:the |her |his |their )?(?:eye )?(?:pressure|iop) (?:at (?:target|goal|the target|the goal)|on target|controlled|under control|ok|okay|good|stable|worse|better|higher|lower|rising|going up|going down|getting (?:worse|better|higher|lower))|(?:did|has) (?:the |her |his )?(?:pressure|iop) (?:gone|go|went) (?:up|down)|how (?:is|are) (?:the |her |his |their )?(?:eye )?(?:pressures?|iops?)(?: doing)?)$`, "i"), "pressure history"],
  [new RegExp(`^(?:is (?:the |her |his |their )?(?:vision|visual acuity) (?:stable|worse|better|the same|dropping|declining|getting (?:worse|better)|going down)|(?:did|has) (?:the |her |his )?vision (?:drop(?:ped)?|gone down|got(?:ten)? (?:worse|better)|worsened|improved)|how is (?:the |her |his |their )?vision(?: doing)?)$`, "i"), "vision history"],
  [new RegExp(`^(?:(?:is|are) ${SHE} (?:getting |doing |any )?(?:worse|better|stable|progressing|ok|okay|well)|is (?:it|this|the disease|her glaucoma|his glaucoma|the glaucoma|her eye|his eye) (?:getting |any )?(?:worse|better|stable|progressing)|how (?:fast )?(?:is|are) ${SHE} (?:doing|progressing)|how (?:has|have) ${SHE} (?:been|been doing)|(?:which|what) eye is (?:the )?(?:worse|better|bad|good)(?: one| eye)?|what should i (?:worry about|watch(?: for)?|look (?:for|at)|check|pay attention to)(?: today)?|(?:give me )?the short version|(?:are there )?any red flags|(?:is there )?anything (?:important|i should know))$`, "i"), "catch me up"],
  [new RegExp(`^(?:what should i do(?: next| now)?|what(?: is|(?:'|\u2019)s) (?:the )?next(?: step)?|what(?: is|(?:'|\u2019)s) next for ${HER}|what do i (?:still )?need to do)$`, "i"), "what is still open"],
  [/^(?:what (?:is|was) the )?highest pressure ever$/i, "highest pressure"],
  [new RegExp(`^(?:what (?:is|was)|what(?:'|\u2019)s) the highest (?:it|(?:the |her |his )?(?:pressure|iop))(?: has| had)?(?: ever)? (?:been|gotten|got|was)$`, "i"), "highest pressure"],
  [new RegExp(`^(?:compare (?:both|the(?: two)?|her|his|their) eyes|compare (?:the )?(?:right (?:eye )?(?:and|with|to) (?:the )?left|left (?:eye )?(?:and|with|to) (?:the )?right)(?: eye)?|(?:what is |what(?:'|\u2019)s )?the difference between (?:the|her|his|both) (?:two )?eyes|is (?:the |her |his )?(?:left|right) eye (?:any )?(?:worse|better) than (?:the |her |his )?(?:left|right)(?: eye)?|(?:are|do) (?:both|the) eyes (?:the same|differ))$`, "i"), "catch me up"],
  [new RegExp(`^(?:(?:(?:is |are )?(?:there )?(?:anything|something) (?:else )?(?:new|different|changed)|any(?:thing)? (?:changes|news)|(?:the )?changes|what(?: is|(?:'|\u2019)s| has)? (?:new|different|changed)|what changes)(?: (?:with|for|on|about) ${HER})?(?:,? (?:since|from) (?:(?:the|her|his|their|our) )?last (?:visit|exam|appointment|time)|,? since then)?)$`, "i"), "what changed since the last visit"],
  [/^(?:(?:(?:give|show) me )?(?:a |the )?(?:quick |short |brief )*(?:summary|overview|recap) of|review|walk me through|go through|open|read(?: me)?|pull up|sum up) (?:(?:the|her|his|their) )?last (two|three|four|five) visits$/i, "summarize the last $1 visits"],
  [new RegExp(`^(?:(?:get|bring) me up to (?:speed|date)|(?:(?:show|give) me )?(?:a |the )?(?:quick |short |brief )*(?:summary|overview|recap|timeline|run ?down)(?: (?:on|about|of|for) ${HER})?|(?:her|his|their) (?:whole |full |eye )*(?:story|timeline|summary|overview|background)|(?:what is |what(?:'|\u2019)s )?(?:her|his|their) (?:eye |ocular |whole )?(?:history|story)|(?:tell me )?about ${HER}|who is this(?: patient)?|what (?:do|should) i (?:need to )?know about ${HER}|what(?: is|(?:'|\u2019)s) going on with ${HER}|(?:catch|fill) me (?:up|in)|(?:remind me )?who ${HER} is|catch me up (?:on|for|with) (?:the |her |his )?(?:right|left|both) eyes?)$`, "i"), "catch me up"],
  [new RegExp(`^(?:(?:(?:are|is) there |has ${SHE} )?(?:any |the |all |show )*${OPEN} (?:items|things|tasks|orders|referrals)|(?:is |are )?(?:there )?(?:anything|something) (?:is )?(?:still )?${OPEN}(?: (?:for|on|with) ${HER})?|(?:what|which) (?:orders|referrals|tasks|orders and referrals) are (?:still )?${OPEN}|are (?:all )?(?:the |her |his )?(?:orders|referrals|tasks) (?:done|finished|complete|still open|open)|what(?: is|(?:'|\u2019)s) left to (?:do|be done)|what (?:still )?(?:needs|has) to be done|what are we (?:still )?waiting for)(?: now| today)?$`, "i"), "what is still open"],
];
/** "And the left eye?" behind a question in own words that was about the right eye: the same question for the other one. Null when it did not name exactly one eye ("which drops are left?" names none). */
export const otherEye = (words: string, eye: "OD" | "OS"): string | null => {
  const ONE = /\b(right|left|Right|Left)(?= eye\b)|(?<!\b(?:referring|the|an|her|his|our) )\b(OD|OS)\b/g, named = new Set([...words.matchAll(ONE)].map((m) => (m[1]?.toLowerCase() ?? (m[2] === "OD" ? "right" : "left"))));      // capitals: "latanoprost od" is once a day, "the referring OD" a person
  if (named.size !== 1 || /\b(?:both|either|other|OU)\b/i.test(words)) return null;
  return /\b(?:right|left)\b/i.test(words.replace(ONE, "")) ? null : words.replace(ONE, (m) => (/^O/.test(m) ? eye : eye === "OD" ? "right" : "left"));      // "Is the right eye worse than the left?"
};
const HELLO = /^(?:(?:ok(?:ay)?|so|hey|hi|well|um+|uh+|let(?:'|\u2019)?s see|please|and|now|(?:can|could) you(?: please)? (?=show|tell|open|give|read|pull|find)|i(?:(?:'|\u2019)d| would) like to (?:see|know)|i (?:want|need) to (?:see|know)|i need|let me see|remind me(?: of)?|do you know)[ ,]+)+/i;
/** "Wait. Last pressure left eye?" A "no" is not one of these: it may be the last word dictated before the press. */
const WAIT = /^(?:(?:oh|oops|wait|sorry|actually|hold on|one (?:moment|second))\b[.,!\s]+)+/i;
const plainly = (s: string) => { const t = bare(s).replace(WAIT, "").replace(HELLO, "").replace(/[,\s]+(?:please|thanks|thank you)(?: very much| so much| a lot)?(?=[\s.?!]*$)/i, "").replace(/[\s.?!]+$/, ""), same = SAME.find(([re]) => re.test(t)); return same ? t.replace(same[0], same[1]) : t.replace(/\b(?:the )?right(?: eye)? and (?:the )?left eye\b|\b(?:the )?left(?: eye)? and (?:the )?right eye\b/i, "both eyes"); };
// "Did the injection help?": what is on file since then, never whether it helped. "Which eye do we inject today?": the injection sheet, and nothing aloud, because the last eye would sound like the answer.
const DONE = "(last |first |latest |most recent )?((?:cataract |glaucoma |eye )?surgery|laser|slt|yag|injection|shot)", AN_EYE = "(?:,? (?:(?:in|on|to|of|for) )?(?:(?:the|her|his) )?(right|left) eye)?";
const HELPED = [new RegExp(`^how (?:well )?did (?:${SHE}|(?:the|her|his) (?:(right|left) )?eyes?) (?:respond|do|react) (?:to|after|with) (?:the |her |his )?${DONE}${AN_EYE}$`, "i"), new RegExp(`^(?:did|has) ()(?:the |her |his )?${DONE}${AN_EYE} (?:help(?:ed)?|work(?:ed)?|do anything|done anything)$`, "i"), new RegExp(`^how (?:well )?did ()(?:the |her |his )?${DONE}${AN_EYE} (?:work|go|do)$`, "i")];
const TODAY = [new RegExp(`^(?:which|what) eye (?:do|are|should) (?:we|i) inject(?:ing)?(?: today| next| now)?$`, "i"), new RegExp(`^(?:is|are) ${SHE} due for (?:a |an |the |her |his |another )?(?:injection|shot|eylea|avastin|vabysmo|lucentis) today$`, "i"), /^(?:what|which) (?:drug|injection) (?:is it |are we (?:giving|injecting|using) )today$/i];
function after(t: string): Ask | null {
  if (TODAY.some((re) => re.test(t))) return { what: "before", eye: null, quiet: true };
  for (const re of HELPED) { const m = re.exec(t); if (m) { const side = (m[1] || m[4] || "").toLowerCase(), last = /first/i.test(m[2] ?? "") ? "first " : /slt|yag|surgery/i.test(m[3]) && !m[2] ? "" : "last "; return { what: "free", eye: null, ask: `what changed since the ${last}${m[3].toLowerCase()}${side && ` in the ${side} eye`}` }; } }
  return null;
}
/** One of our wordings, whole? "Thank you" is politeness here (and what the engine likes to hear in silence): it closes nothing. */
const known = (s: string): Found | null => { if (POLITE.test(s)) return null; const own = after(plainly(s)); if (own) return { ...own, words: s, start: 0, end: 0 }; const q = questions(`Chart, ${plainly(s)}`); return q.length === 1 && q[0].start === 0 ? { ...q[0], words: s, start: 0, end: 0 } : null; };

const FILLER = /^(?:[\s.,!?]|\b(?:um+|uh+|hm+|mm+|er|erm|so|okay|ok|and|the|you|thanks?|thank you|very much|please|bye)\b)*$/i, POLITE = /^[\s.,!?]*(?:please|(?:ok(?:ay)?,? )?(?:thanks|thank you)(?: a lot| very much| so much)?)[\s.,!?]*$/i, OFF = /^(?:never ?mind|cancel(?: that)?|stop)[.!]*$/i;
const ASK = /^(?:what|when|why|who|which|how|where|was|were|did|does|do|has|have|had|is|are|any|show|open (?:the|her|his|up)|find|tell me|give me|pull|bring|compare|list|look|search|check|latest|last|lowest|previous|can you|could you|(?:can|could|may) (?:she|he|they|the patient|this patient) (?:still )?(?:take|use|tolerate))\b/i, MARK = /\?\s*$/;
const BROAD = /^(?:(?:tell me |show me )?(?:everything|all) (?:about|on|for) |(?:(?:any|the|all) )*changes (?:since|after|in)\b)/i;      // questions without a word that asks
const asking = (s: string) => ASK.test(s.replace(HELLO, "").trim()), marked = (s: string) => MARK.test(s) && /[a-z]/i.test(s);
const terms = new Set([...TERMS.map((w) => w.toLowerCase()), ..."lids lid lashes conj lens lenses iris iol pciol pseudophakia pseudophakic phakic cell cells flare ulcer ulcers clear flat normal quiet trace drusen fluid edema hemorrhage hemorrhages guttata guttae scar plus tear tears attached detached cup disc discs pink sharp stable worse better assessment impression plan return start stop continue refer pvd ns rapd pupil pupils abrasion blepharitis visual repeat chalazion membrane floaters injected follow".split(" ")]);
const STATE = /\b(?:clear|flat|normal|quiet|deep|round|reactive|intact|pink|sharp|healthy|unremarkable|plus|trace|injected|attached|detached|ulcers?|edema|drusen|hemorrhages?|scars?|abrasion|infiltrate|tears?|fluid|cells?|flare)\b/i;
const STRUCTURE = /^(?:(?:the |a |no )?(?:(?:right|left|both) eyes?,? )?(?:lids?|lashes|conj\w*|scler\w*|corneas?|corneal|anterior chambers?|chambers?|iris|irides|lens(?:es)?|vitreous|discs?|optic nerves?|nerves?|macula[er]?|fovea|vessels|periphery|retinas?|pupils?|angles?)|assessment|impression|plan)\b/i;
/** A sentence that is dictated, whatever button was pressed. */
const dictated = (s: string) => !MARK.test(s) && !asking(s) && STRUCTURE.test(s.trim()) && (STATE.test(s) || /^(?:assessment|impression|plan)\b/i.test(s.trim()));
/** Two words or more, one of them of an exam or a plan. */
const exam = (s: string) => !MARK.test(s) && /\S\s+\S/.test(s) && (s.toLowerCase().match(/[a-z]+/g) ?? []).some((w) => terms.has(w));
/** Behind a comma of a free question: a value, an eye beside other words, or what the patient says is dictated too ("Why was timolol stopped, vision 20/40 right eye"). */
const beside = (s: string) => dictated(s) || exam(s) || (!MARK.test(s) && !PART.test(s) && !SORRY.test(s) && /\S\s+\S/.test(s) && (/\d/.test(s) || (/\b(?:right|left|both) eyes?\b/i.test(s) && !eyeOf(s)) || /^(?:she|he|they|(?:the )?patient|no|denies|reports)\b/i.test(s)));
/** "Can she take timolol" and "Which pressure drops are left" are whole: behind the comma stands another drug, an eye, a remark to the question, or something dictated ("allergic to sulfa", "wheezes at night"). */
const WHOLE = /^(?:(?:can|could|may) (?:she|he|they|the patient|this patient) (?:still )?(?:take|use|tolerate) (.+)|(?:what|which) (?:eye )?(?:pressure|glaucoma) (?:drops|medications|medicines|options) (?:are left|has (?:she|he) (?:not |already )?(?:tried|had|used|failed)))$/i;
const closed = (front: string, s: string) => { const m = WHOLE.exec(front.replace(HELLO, "").replace(/[\s.?!]+$/, "")), t = s.replace(SORRY, ""), w = t.toLowerCase().match(/[a-z]+/g) ?? []; return !!m && (!m[1] || m[1].toLowerCase().split(/[\s,]+/).every((x) => PARTS.has(x))) && !MARK.test(s) && !PART.test(t) && !POLITE.test(s) && !eyeOf(t) && !w.every((x) => PARTS.has(x) || /^(?:right|yes|or|no|not)$/.test(x)); };
/** What may follow a question behind a comma and still be part of it. Everything else there is dictated ("Last pressure right eye, PCIOL centered"). */
const PART = /^(?:(?:with(?:out)?|before|after|since|during|in|at|from|on|by|under|and|or|but|not|the|last|this|ever|please|today|now|then|her|his|for|of)\b)/i, SEP = /\s*[,;:]\s+|\s+[-\u2013\u2014]\s+/g;

const EYES: [RegExp, Exclude<Eye, null>][] = [[/^(?:both(?: eyes)?|o\.?\s?u\.?)$/i, "OU"], [/^(?:right(?: eye)?|o\.?\s?d\.?)$/i, "OD"], [/^(?:left(?: eye)?|o\.?\s?s\.?)$/i, "OS"]];
const eyeOf = (s: string): Exclude<Eye, null> | null => { const t = s.replace(/^[\s,.]*(?:(?:in|of|for|on) )?(?:the )?/i, "").replace(/[\s,.?!]+$/, ""); return EYES.find(([re]) => re.test(t))?.[1] ?? null; };
const names = /\b(?:right|left|both) eyes?\b|\bO\.?\s?[DSU]\b/;
const SORRY = /^[\s,]*(?:(?:no|oh|oops|sorry|wait|actually|correction|i mean|i meant|excuse me|scratch that|make that|rather|not that)\b[\s,.]*)+/i, SORRY_END = /[\s,]+(?:sorry|i mean|i meant|rather|actually|correction)[\s.,!?]*$/i;
/** "Sorry, left eye." / "No, last vision." / "Left eye." behind a question: part of it. `more` = something is dictated behind it, and then an eye by itself may be the heading of that. */
function corrected(q: Found, s: string, more: boolean): Found | null {
  const t = s.replace(SORRY, "").replace(SORRY_END, ""), again = t !== s, words = `${q.words} ${s}`.trim(), eye = eyeOf(t.replace(/^and\s+/i, "")), and = /^\s*and\b/i.test(t);
  if (eye && (again || and || !more)) return { ...q, words, eye: again && !and ? eye : q.eye && q.eye !== eye ? null : eye };
  const other = again ? known(t) : null; return other && other.what !== "same" ? { ...other, words } : null;
}
/** The part of the raw sentence that belongs to `end`, the end of its words: a place where words are missing travels with what stands beside it. */
const tail = (raw: string, end: string) => { let i = raw.length, n = end.replace(/\s/g, "").length; while (i > 0 && n > 0) { i--; if (/\S/.test(raw[i]) && !GAP.test(raw[i])) n--; } while (i > 0 && (GAP.test(raw[i - 1]) || (raw[i - 1] === " " && i > 1 && GAP.test(raw[i - 2])))) i--; return raw.slice(i); };
/** A question, and behind a comma something that corrects it or is dictated. `rest` = how much of the end that is. */
function before(s: string): { q: Found; rest: number } | null {
  let eyed: { q: Found; rest: number } | null = null, all = [...s.matchAll(SEP)].filter((m) => !(/\b[a-z]{3,9}\.? \d{1,2}(?:st|nd|rd|th)?$/i.test(s.slice(0, m.index)) && /^(?:19|20)\d\d\b/.test(s.slice(m.index + m[0].length))));      // the comma of "March 10, 2025" ends nothing
 
  for (const m of [...all].reverse()) {
    const front = s.slice(0, m.index).trim(), rest = s.slice(m.index + m[0].length), q = known(front); if (!q) continue;
    const fix = corrected(q, rest, false); if (fix && SORRY.test(rest)) return { q: { ...fix, words: s.trim() }, rest: 0 };
    if (MARK.test(rest) || (PART.test(rest) && !exam(rest))) continue;
    // "Last pressure, left eye, corneal ulcer.": whose is the eye? It stays with the finding, and the question is answered for both
    if (all.length > 1 && eyeOf(front.split(/[,;:]/).at(-1)!) && !names.test(rest.split(/[,.]/)[0])) { eyed = { q, rest: rest.length }; continue; }
    return { q, rest: rest.length };
  }
  if (eyed) return eyed;
  if (asking(s) || BROAD.test(s.replace(HELLO, "").trim())) for (const m of all) { const rest = s.slice(m.index + m[0].length); if (beside(rest) || closed(s.slice(0, m.index).trim(), rest)) { const words = s.slice(0, m.index).trim(), a = words.split(SEP), eye = a.length > 1 && eyeOf(a.at(-1)!) && !names.test(rest.split(/[,.]/)[0]); return { q: free(eye ? words.slice(0, words.lastIndexOf(a.at(-1)!)).replace(/[\s,;:]+$/, "") : words), rest: rest.length + (eye ? s.slice(words.lastIndexOf(a.at(-1)!), m.index + m[0].length).length : 0) }; } }
  return null;
}
const free = (words: string): Found => ({ what: "free", eye: null, words, start: 0, end: 0 });
/** One character for a place where somebody spoke and no words came (useDictation.ts `lost`): it goes where the words beside it go, and never out of the text because a question stood near it. */
export const gap = (i: number) => String.fromCharCode(0xe000 + i);
const GAP = /[\ue000-\uf8ff]/, GAPS = /[\ue000-\uf8ff]/g;
const SHORT = /(?:^|[\s(])(?:dr|mr|mrs|ms|st|vs|approx|[a-z](?:\.[a-z])+)$/i;
/** Sentences. "Dr. Kim", "b.i.d. stopped" and "30.5" do not end one, a gap at the edge of one stands by itself. */
export function sentences(text: string): { s: string; raw: string }[] {
  const out: string[] = []; let from = 0;
  for (const m of text.matchAll(/[.?!]+(?=[\s\ue000-\uf8ff]|$)/g)) { const next = text.slice(m.index + m[0].length).replace(GAPS, "").trimStart()[0] ?? ""; if (m[0] === "." && SHORT.test(text.slice(from, m.index)) && (/[a-z]/.test(next) || !/\.[a-z]$/i.test(text.slice(0, m.index))) && next) continue; out.push(text.slice(from, m.index + m[0].length)); from = m.index + m[0].length; }
  out.push(text.slice(from));
  return out.flatMap((x) => { const m = /^([\s\ue000-\uf8ff]*)([^]*?)([\s\ue000-\uf8ff]*)$/.exec(x)!, lone = (g: string) => (g.match(GAPS) ?? []).map((raw) => ({ s: "", raw })); return [...lone(m[1]), ...(m[2] ? [{ s: m[2].replace(GAPS, " ").replace(/\s+/g, " ").trim(), raw: m[2] }] : []), ...lone(m[3])]; });
}
/** From where on a reminder may hold something dictated: -1 = nowhere. Behind a comma only words that are known to be its own are not ("before she leaves", "and give her the drops"); in front of one, a state or a number of the exam. */
const OWN = /^(?:(?:before|after|when) (?:she|he|they|the patient|i|we) \w+|before (?:the )?(?:drops|dilation|laser|injection)|later|again|today|tomorrow|(?:(?:and|or|then|to|also) )+(?:give|check|recheck|call|ask|tell|show|order|look|measure|repeat|send|write|print|book|add)\b.*)$/i;
/** A state or a number of the exam in these words. */
export const VALUE = (s: string) => STATE.test(s) || (/\d/.test(s) && /\b(?:eyes?|pressures?|iop|vision|cups?)\b/i.test(s));
export function findingIn(s: string): number {
  const r = reminder(s); if (!r) return -1;
  let eye = -1, front = s.length;
  const found = () => {
    for (const m of s.matchAll(SEP)) {
      const at = m.index + m[0].length, t = s.slice(at).split(SEP)[0].replace(/[\s.?!]+$/, ""); if (at <= r.at) continue;
      front = Math.min(front, m.index);
      if (eyeOf(t.replace(SORRY, ""))) { if (eye < 0) eye = at; continue; }
      if ((OWN.test(t) && !VALUE(t)) || POLITE.test(t) || !t.replace(SORRY, "").trim()) continue;
      return eye >= 0 ? eye : at;
    }
    return -1;
  }, at = found();
  return VALUE(s.slice(r.at, front)) ? 0 : at;
}
/** Behind a comma stands something of today's exam: "do gonio next visit, lens clear both eyes". */
export const holdsFinding = (s: string) => !/^\W*(?:and |also |so )*if\b/i.test(s) && [...s.matchAll(SEP)].some((m) => { const t = s.slice(m.index + m[0].length); return !/^\s*:/.test(m[0]) && !/^(?:if|unless|when|because|and if)\b/i.test(t) && VALUE(t.split(SEP)[0]); });
const BACK = /^(?:never ?mind(?: that| it)?|cancel (?:it|that|(?:the|that|this) reminder)|scratch (?:that|it)|forget (?:about )?(?:it|that)|no reminder)[.!]*$/i;
/** Reminders among what was said. Each keeps its whole sentence; what may be a finding in it goes into the dictated text as well: twice is seen, not at all is lost. Every other sentence is what it would be without them,
 *  but one that is no plain question stays dictated. Nothing dictated (`live` false): a remark behind a reminder belongs to it. */
function withReminders(parts: { s: string; raw: string }[], live: boolean): { asks: Found[]; rest: string } {
  const asks: Found[] = [], rest: string[] = [], plain = (s: string) => !!known(s) || (marked(s) && asking(s));
  for (let i = 0; i < parts.length;) {
    const { s } = parts[i];
    if (s && reminder(s)) { const at = live ? findingIn(s) : -1; asks.push({ what: "remind", eye: null, ask: s, words: s, start: 0, end: 0 }); if (at >= 0) rest.push(s.slice(at)); i++; continue; }
    let end = i; while (end < parts.length && !(parts[end].s && reminder(parts[end].s))) end++;
    const mine = asks.at(-1)?.what === "remind" ? asks.at(-1)! : null, more = parts.slice(i, end).filter((p) => p.s), t = s.replace(SORRY, "");
    if (mine && s && (POLITE.test(s) || OFF.test(s) || BACK.test(s) || BACK.test(t))) { mine.words += ` ${s}`; if (!POLITE.test(s)) mine.ask = ""; i++; continue; }
    if (mine && s && t !== s && !/^no [a-z]/i.test(s) && !known(s)) { mine.words += ` ${s}`; mine.ask += ` ${s}`; if (live && !eyeOf(t)) rest.push(parts[i].raw); i++; continue; }      // "No, the lids."
    if (mine && more.length === 1 && s && eyeOf(s)) { mine.words += ` ${s}`; mine.ask += ` ${s}`; i++; continue; }
    const join = (from: number, to: number) => parts.slice(from, to).map((p) => p.raw).join(" ").trim();
    let ask = i; while (ask < end && !(parts[ask].s && (plain(parts[ask].s) || (!live && asking(parts[ask].s))))) ask++;      // in front of the first question: dictated
    const words = join(i, live ? ask : end);
    if (ask < end) { if (live && words) rest.push(words); const h = heard(live ? join(ask, end) : words, live); asks.push(...h.asks); if (h.rest) rest.push(h.rest); }
    else if (live) rest.push(words);
    else if (mine) { mine.words += ` ${words}`; mine.ask += ` ${words}`; }
    else if (parts[end]) { const { s } = parts[end]; asks.push({ what: "remind", eye: null, ask: s, words: `${words} ${s}`, start: 0, end: 0 }); end++; }
    i = end;
  }
  return { asks, rest: rest.join(" ").replace(/ +/g, " ").trim() };
}
/** What was asked, and `rest` = what was dictated in the same breath: while somebody dictates (`live`) it goes into the text, and the page says so. No word is in neither, except "um".
 *  While dictating a question is ONE sentence (with its correction, and "She had a laser. When was that?"): everything else is dictated, whatever it sounds like. */
export function heard(text: string, live: boolean): { asks: Found[]; rest: string } {
  const parts: { s: string; raw: string }[] = [], asks: Found[] = [], rest: string[] = [];
  const goesOn = (p: string, x: string) => (/\bremind me to[.?!]*$/i.test(p) && !dictated(x) && !VALUE(x)) || (/\bremind me[.?!]*$/i.test(p) && /^(?:to|about|that|not)\b/i.test(x))      // a breath in the middle of it
    || ((!`${p} `.replace(WAIT, "").trim() || (parts.length > 1 && !p.replace(SORRY, "").replace(/[\s.,!?]/g, ""))) && !!(eyeOf(x) || known(x) || reminder(x)));      // "Sorry. Left eye."
  for (const x of sentences(text)) { const p = parts.at(-1); if (p?.s && x.s && goesOn(p.s, x.s)) { p.s += ` ${x.s}`; p.raw += ` ${x.raw}`; } else parts.push(x); }
  for (let i = 0; i < parts.length; i++) {      // "Lens clear, remind me to check the angle."
    const { s, raw } = parts[i]; if (!/remind me/i.test(s) || reminder(s)) continue;
    const m = [...s.matchAll(SEP)].find((m) => reminder(s.slice(m.index + m[0].length))); if (!m) continue;
    const end = s.slice(m.index + m[0].length), last = tail(raw, end); parts.splice(i, 1, { s: s.slice(0, m.index), raw: raw.slice(0, raw.length - last.length).replace(/[\s,;:\u2013\u2014-]+$/, "") + "." }, { s: end, raw: last }); i++;
  }
  if (FILLER.test(text.replace(GAPS, ""))) return { asks, rest: live ? parts.filter((p) => !p.s).map((p) => p.raw).join(" ") : "" };
  if (parts.some((p) => reminder(p.s))) return withReminders(parts, live);
  const again = parts.find((p) => p.s), more = parts.filter((p) => p.s).length > 1, eye = again && !(more && !marked(again.s) && !live) && (/^\W*and\b/i.test(again.s) || (marked(again.s) && !more)) ? eyeOf(again.s.replace(/^\W*and\s+/i, "")) : null;      // "And the left eye?" alone, or in front of what is dictated
  if (eye) { const at = parts.indexOf(again!), h = more ? heard(parts.slice(at + 1).map((p) => p.raw).join(" "), live) : { asks: [], rest: "" }; const twice = live && more && !marked(again!.s);      // the eye of the finding behind it, or of the question? Then it stands in both
    return { asks: [{ what: "same", eye, words: again!.s, start: 0, end: 0 }, ...h.asks], rest: live ? [...parts.slice(0, at).map((p) => p.raw), ...(twice ? [again!.raw] : []), h.rest].join(" ").trim() : h.rest }; }
  const from = (i: number, n: number) => parts.slice(i, i + n).map((p) => p.s).join(" "), whole = (i: number, n: number) => parts.slice(i, i + n).every((p) => p.s), question = (p: string) => !!known(p) || (marked(p) && asking(p));
  const told = (i: number) => parts.slice(i).some(({ s }) => s && !POLITE.test(s) && !FILLER.test(s) && !question(s)), later = (i: number) => parts.slice(i).some(({ s }) => s && (known(s) || marked(s)));
  const put = (i: number) => { rest.push(parts[i].raw); };
  for (let i = 0; i < parts.length;) {
    const { s, raw } = parts[i], q = asks.at(-1);
    if (!s) { if (live) put(i); i++; continue; }
    if (POLITE.test(s) || FILLER.test(s) || (OFF.test(s) && q && !told(i + 1))) { if (q) q.words += ` ${s}`; i++; continue; }
    const fix = q && !rest.length ? corrected(q, s, live && told(i + 1)) : null; if (fix) { asks[asks.length - 1] = fix; i++; continue; }
    if (live && !q && eyeOf(s) && later(i + 1)) { put(i); i++; continue; }      // "Left eye. Last pressure?": the eye of the finding before the press, or of the question? It stays in the text, and the page shows it
    let n = Math.min(4, parts.length - i), hit: Found | null = null;
    for (; n > 0; n--) { const w = from(i, n); hit = whole(i, n) ? known(w) : null; if (hit && q && !marked(w) && !asking(w)) hit = null; if (hit && n > 1 && live && eyeOf(parts[i + n - 1].s) && told(i + n)) hit = null; if (hit) break; }      // the longest first: "Last pressure. Right eye."
    if (hit && !(q && hit.what === "close")) { asks.push(hit); i += n; continue; }
    if (live) {
      const split = !q ? before(s) : null; if (split) { asks.push(split.q); if (split.rest) rest.push(tail(raw, s.slice(s.length - split.rest))); i++; continue; }
      if (asking(s) && (marked(s) || !(q || rest.length))) { asks.push(free(s)); i++; continue; }
      const next = parts[i + 1]?.s ?? "", told2 = /^(?:she|he|they|the patient|there)\b/i.test(s) && marked(next) && /\b(?:that|it|this|then|those)\b/i.test(next) && !known(next) && !exam(s);      // "She had a laser in March. When was that?"
      if (!q && told2) { asks.push(free(`${s} ${next}`)); i += 2; continue; }
      if (q || rest.length || later(i + 1) || dictated(s)) { put(i); i++; continue; }
      asks.push(free(s)); i++; continue;
    }
    const split = !q ? before(s) : null; if (split && exam(s.slice(s.length - split.rest))) { asks.push(split.q); if (split.rest) rest.push(s.slice(s.length - split.rest)); i++; continue; }
    if (asking(s) && (!q || marked(s))) { asks.push(free(s)); i++; continue; }
    if (q) { rest.push(s); i++; continue; }
    const mark = parts.slice(i).findIndex((x) => marked(x.s)), end = mark >= 0 ? i + mark + 1 : parts.length; asks.push(free(from(i, end - i))); i = end;
  }
  const said = rest.join(" ").replace(/ +/g, " ").trim();
  if (!live && said) { if (asks.length) asks[asks.length - 1].words += ` ${said}`; else asks.push(free(said)); }         // nothing is being dictated: it is shown with the question
  return { asks, rest: live ? said : "" };
}
/** Said soon after an answered question by press, and by the sound of it still a part of that question: "before the laser?", "sorry, left eye". It stays in the text; the page offers to answer the whole question instead. */
export function joined(before: string, said: string): Found | null {
  const s = said.trim(), t = s.replace(SORRY, ""), and = s.replace(/^and\s+/i, ""), ask = (x: string) => heard(x, false).asks.at(-1) ?? null; if (!s) return null;
  if (/\b(?:the|before|after|in|of|on|since|an?|her|his|for|to|and|with|under|at)[\s.?\u2026]*$/i.test(before) && s.split(/\s+/).length <= 6 && !exam(s)) return ask(`${before.replace(/[\s.?\u2026]+$/, "")} ${s}`);
  if (eyeOf(s) || eyeOf(and) || (t !== s && (eyeOf(t) || known(t))) || (and !== s && known(and))) return ask(`${before.replace(/[\s.?]+$/, "")}. ${s}`);
  const back = /\b(?:since|after|before|between)\b(?!.*\b(?:since|after|before)\b)/i; if (t !== s && /^(?:since|after|before) \w+ ?\w/i.test(t) && !/\d\/\d/.test(t) && back.test(before) && !exam(t)) return ask(before.slice(0, before.search(back)) + t);      // "What is new since the last visit? Sorry, since the laser."
  return /^[^.!?]{1,80}\?$/.test(s) ? known(s) ?? ask(`${before.replace(/[\s.?]+$/, "")} ${s}`) : null;
}
