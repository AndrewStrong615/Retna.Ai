// "Chart, last pressure right eye?": a question to the assistant, said in the middle of a dictation. Pure (e2e/assistant_unit.mjs).
// A question is taken out of the dictated text, so the rule is strict: it begins with the word "chart" at the start of a sentence, EVERY word behind it belongs
// to one of the wordings below, and NOTHING is said behind it, because who asks waits for the answer ("Chart, last pressure right eye. 18." is dictated). Anything
// else stays in the text, word for word: a finding must never disappear, nor lose its heading or its eye, because it sounded like a question.
import { edits, findNames, PARTS } from "../speech/names.ts";
export type What = "pressure" | "highest" | "target" | "vision" | "injection" | "thickness" | "allergies" | "medicines" | "visit" | "missing" | "repeat" | "close"
  | "oct" | "photo" | "field" | "exam" | "treatments" | "report" | "before" | "same" | "free" | "pressures" | "visions" | "today" | "patient" | "remind";      // remind: words of the doctor to be shown again before the patient leaves (remind.ts); patient: what is on the screen, large and in plain words for the patient; before: what is looked at before an injection; same: "what about the left eye?"; free: any other question, looked up in the whole record
export type Eye = "OD" | "OS" | "OU" | null;                       // null: none was named, so both are answered, each by its name
/** `ask` = the wording the server is asked with, where the doctor may have said it in many ways. */
export type Ask = { what: What; eye: Eye; ask?: string; patient?: true; quiet?: true };      // quiet: what is said aloud could be heard as the answer (the last injection, when somebody asks which eye is next)
export type Found = Ask & { start: number; end: number; words: string };

const HEY = "(?:(?:hey|ok|okay|hi)[ ,]+)?"; export const WAKE = `${HEY}(?:charts?|charte|char|charred|charque|chard|chart's|charge|shark)`;
const EYES: [RegExp, Eye][] = [
  [/\b(?:(?:in|of|for|on|from) )?(?:the )?(?:both eyes?|o ?u|each eye)\b/, "OU"],
  [/\b(?:(?:in|of|for|on|from) )?(?:the )?(?:(?:right|write|rite|ride|rate|wright) (?:eyes?|i|ey|hi)|o ?d)\b/, "OD"],   // how the speech engine writes "right eye"
  [/\b(?:(?:in|of|for|on|from) )?(?:the )?(?:(?:left|lef|lift) (?:eyes?|i|ey|hi)|o ?s)\b/, "OS"]];      // "right" alone may mean "correct", and "left" what remains
const LEAD = /^(?:(?:please|what is|what s|whats|what was|what were|what are|what|when was|when is|is|tell me|give me|read me|read|show me|show|open up|open|pull up|bring up|put up|display|let me see|can you|could you|and|is there|are there|do we have|do you have|does (?:she|he|the patient|this patient) have|has (?:she|he) had|did (?:she|he) (?:last )?have|find|get|list|look up|check|how (?:long|many weeks|many months) (?:ago )?(?:since|is|was)|date of|how high (?:is|was)|how about|what about) )+/;
const OWN = /\b(?:the|a|an|his|her|their|this|that|patient s|patients|my|any|please|for me|again please|now|currently|current|today s|is (?:she|he) (?:on|using|taking)|(?:she|he) (?:on|using|taking)|it been since) ?\b/g;
const LAST = "(?:last |previous |prior |latest |most recent |earlier )?", TAIL = "(?: last time| last visit| at the last visit| from last time| from last visit| on file| list| results?)?";
const WORDINGS: [What, string][] = [
  ["pressure", "(?:eye )?(?:pressures?|iops?|i o p|intraocular pressures?)(?: today)?"], ["highest", "(?:highest|maximum|max|peak) (?:eye )?(?:pressures?|iops?|i o p)|t ?max"],
  ["target", "(?:target|goal)(?: pressures?| iops?| i o p)?|(?:pressure|iop) (?:target|goal)"], ["vision", "(?:visions?|visual acuity|visual acuities|acuity|v ?a)(?: today)?"],
  ["injection", "(?:intravitreal )?(?:injections?|shots?)|(?:eylea|avastin|vabysmo|lucentis|anti vegf)(?: injections?| shots?)?"], ["thickness", "(?:central )?(?:corneal? )?thickness(?:es)?|pachymetry|pachy|c ?c ?t|how thick is the cornea"], ["allergies", "(?:drug |medication )?allerg(?:y|ies)|(?:patient |he |she |they )?allergic(?: to)?(?: anything| what)?"],
  ["medicines", "(?:eye |glaucoma )?(?:medications?|medicines?|meds?|drops)|what is (?:she|he) (?:taking|using)"], ["visit", "(?:visits?|visit notes?|notes?|plans?|visit plan|visit s plan|assessments?)|when was (?:she|he) last seen"],
  ["missing", "(?:what |what is |what s |anything |something )(?:still |else )?(?:is )?(?:missing|left|forgotten)|what did i (?:forget|miss)|what am i (?:missing|forgetting)|am i missing (?:anything|something)|did i (?:forget|miss)(?: anything| something)?|(?:anything|what) else"],
  ["repeat", "repeat(?: it| that)?|say (?:it|that)|say (?:it |that )?again|again|once more|one more time|(?:please )?say that again please"], ["close", "(?:go )?back to (?:the|her|his|their) chart|close(?: it| that| this| the (?:page|screen|oct|scans?|photos?|pictures?|fields?|chart|records?|window))?|hide(?: it| that| this)?|thank you(?: very much)?|thanks|stop(?: talking)?|quiet|be quiet|never ?mind|cancel"],
  ["oct", "(?:(?:macular?|optic nerve|nerve|rnfl) )?(?:o ?c ?t|optical coherence tomography)(?: scans?| macula| (?:optic )?nerve| rnfl)?|rnfl|nerve fiber layer|scans?"], ["photo", "(?:fundus |retinal? )?(?:photos?|pictures?|photographs?|images?)"],
  ["field", "(?:visual )?fields?(?: tests?)?"], ["exam", "(?:eye )?(?:exams?|examinations?|findings)"], ["treatments", "treatments?|(?:treatment|injection) history|lasers?"],
  ["report", "(?:outside )?reports?"],
  ["today", "why (?:is|are|did|has) (?:she|he|they|the patient|this patient) (?:here|coming|come|come in)(?: today)?|what (?:brings|brought) (?:her|him|them|the patient|this patient)(?: in| here)?(?: today)?|what did the tech(?:nician)? (?:write|find|measure|enter|note|do)(?: down)?(?: today)?|is (?:she|he|the patient|this patient) (?:already )?dilated(?: yet| today| already| now)?|has (?:she|he|the patient|this patient) been dilated (?:yet|today|already)"]];
const PATH = "(?:history|histories|trends?|graph|curve|over time|over (?:the )?years|so far)", PAST = "(?:past|previous|earlier|old|prior)";
for (const [what, w, many] of [["pressures", "(?:intraocular )?(?:pressures?|iops?|i o p)", "(?:intraocular )?(?:pressures|iops)"], ["visions", "(?:visions?|visual acuity|visual acuities|acuity|acuities|v ?a)", "(?:visions|visual acuities|acuities)"]] as [What, string, string][])      // all of them, drawn over the years, with what was done in between
  WORDINGS.unshift([what, `(?:eye |all )?${w}(?: readings?)? ${PATH}|(?:history|trend|graph|curve) of (?:eye )?${w}|all (?:of )?(?:eye )?${w}|(?:all |${PAST} )(?:eye )?${w} readings|${PAST} (?:eye )?${many}|(?:plot|graph|draw) (?:the |all )?(?:eye )?${many}|(?:(?:how|what) )?(?:has|have) (?:eye )?${w} (?:been|changed)(?: doing| running)?(?: over time| over the years)?|how is (?:eye )?${w} trending`]);
const ALONE: What[] = ["missing", "repeat", "close", "allergies", "medicines", "visit", "today"];     // an eye behind these is no wording of ours
const FORMS = WORDINGS.map(([what, w]) => [what, new RegExp(what === "today" ? `^(?:${w})$` : `^${LAST}(?:${w})${TAIL}$`)] as const);

const flat = (s: string) => s.toLowerCase().replace(/[’']/g, " ").replace(/[^a-z0-9]+/g, " ").trim();
// "injection check" and nothing looser: "Chart open. Time out.", "Chart and pre-injection checklist." are dictated on every injection day
const CHECK = /^(?:(?:please )?(?:run|start|show|show me) )?(?:an? |the )?(?:pre ?)?(?:injection|shot) (?:safety )?checks?(?: please)?$/;
// "Chart, catch me up.", "Chart, what is still open?": the whole record on one page (backend/app/story.py). Whole forms only: "Chart. Summary: ..." and "Chart, history of ..." are dictated
const HERS = "(?: (?:on|about|of|for) (?:her|him|them|this patient|the patient))?", OPEN = "(?:open|outstanding|pending|overdue)";
const STORY = new RegExp(`^(?:please )?(?:(?:can|could) you )?(?:(?:catch me up|bring me up to (?:speed|date)|fill me in|refresh my memory|(?:give|show) me (?:an? |the )?(?:quick |short |brief )?(?:summary|overview|run ?down|recap))${HERS}|summari[sz]e (?:her|him|this patient|the patient|(?:her|his|their|this|the) chart))(?: please)?$`);
const STANDS = new RegExp(`^(?:please )?(?:(?:what is|what s|is anything|is there anything|is something) (?:still )?${OPEN}${HERS}|(?:is|are) (?:she|he|they|the patient|this patient) (?:over)?due for (?:anything|something)|what (?:is|are) (?:she|he|they|the patient|this patient) (?:over)?due for)(?: please)?$`);
// "Chart, what changed since the last visit?" (backend/app/since.py), "Chart, summarize the last three visits.": whole forms only, too
const CHANGED = /^(?:please )?(?:(?:what|what s|what has|what is) (?:changed|new|different|happened)|(?:has anything|is anything) (?:changed|new|different|happened)) since (?:(?:the|her|his|their) )?last (?:visit|exam|appointment|time)$/, BESIDE = /^(?:please )?compare (?:(?:the|today s|this|her|his|their) )?(?:eye )?exam (?:to|with) (?:(?:the|her|his|their) )?last (?:visit|exam|time)$/, NEWEST = /^(?:please )?(?:summari[sz]e|go over|show me|show) (?:(?:the|her|his|their) )?last (two|three|four|five) visits(?: please)?$/;
// "Chart, show the patient the last OCT, right eye." "Show her pressure" is a question of the doctor's own: beside "her" it takes a second "the" / "her"
const SHOW = "^(?:please )?(?:let s |(?:can|could|would) you (?:please )?)?show ", FACING = new RegExp(`${SHOW}(?:(?:(?:the|this) )?patient(?: (?:the|her|his|their))?|(?:her|him|them) (?:the|her|his|their)) (?!s )(.+)$`), TURNED = new RegExp(`${SHOW}(.+) to (?:(?:the|this) patient|her|him|them)$`), FACES: Partial<Record<What, What>> = { pressure: "pressures", pressures: "pressures", vision: "visions", visions: "visions", oct: "oct", photo: "photo", field: "field" };
/** The words behind "chart" as a question, or null: one word that is not in the wordings, or two eyes, and it is none. */
export function read(words: string): Ask | null {
  let t = ` ${flat(words)} `.replace(/\bo s c t\b|\bo\.c\.t\b/g, "oct"), eye: Eye = null;
  if (/\d/.test(t)) return null;
  t = t.replace(/ (?:uh|um|er) /g, " ");
  if (/^ (?:(?:she|he|they|patient|the patient) |had |do )/.test(t)) return null;                                          // somebody tells, and does not ask
  if (/^ (?:get|check|find) |\b(?:eylea|avastin|vabysmo|lucentis|anti vegf)\b/.test(t) && !/\b(?:last|latest|previous|prior|most recent|when|how long|earlier)\b/.test(t)) return null;      // "get OCT left eye" is an order
  if (/^(?:please )?(?:let s |(?:can|could|would) you (?:please )?)?show (?:(?:this |it )?to )?(?:the |this )?patient(?: (?:this|that))?(?: please)?$/.test(t.trim())) return { what: "patient", eye: null };
  const facing = FACING.exec(t.trim()) ?? TURNED.exec(t.trim()), what = facing && read(facing[1]);
  if (what && FACES[what.what]) return { what: FACES[what.what]!, eye: what.eye, patient: true };
  if (STORY.test(t.trim())) return { what: "free", eye: null, ask: "catch me up" };
  if (STANDS.test(t.trim())) return { what: "free", eye: null, ask: "what is still open" };
  if (CHANGED.test(t.trim())) return { what: "free", eye: null, ask: "what changed since the last visit" };
  if (BESIDE.test(t.trim())) return { what: "free", eye: null, ask: "compare the exam with last time" };
  const newest = NEWEST.exec(t.trim()); if (newest) return { what: "free", eye: null, ask: `summarize the last ${newest[1]} visits` };
  t = t.trim().replace(/\b((?:pressures?|iops?|i o p|visions?|v ?a|acuity)(?: today)?) (right|left)$/, "$1 $2 eye");      // only there can it be nothing but an eye
  for (const [what, form] of FORMS) if (form.test(t)) return { what, eye };      // before an eye is looked for: "what is left"
  for (const [re, e] of EYES) { const m = re.exec(t); if (!m) continue; if (eye) return null; eye = e; t = (t.slice(0, m.index) + " " + t.slice(m.index + m[0].length)).replace(/\s+/g, " ").trim(); }
  if (eye && /^(?:and|(?:and )?(?:what|how) about)$/.test(t)) return { what: "same", eye };
  if (CHECK.test(t)) return { what: "before", eye: eye === "OU" ? null : eye };
  t = t.replace(LEAD, "").replace(OWN, "").replace(/\s+/g, " ").trim();
  const hit = FORMS.find(([, form]) => form.test(t));
  return !hit || (eye && ALONE.includes(hit[0])) ? null : { what: hit[0], eye };
}

const START = new RegExp(`(^|[.?!\\n]\\s*)(${WAKE})\\b|([,;]\\s*)(${HEY}chart)\\b`, "gi");
// In the middle of a sentence "chart" is mostly a thing ("reviewed old records, chart, medications"): there it takes words that ask, and no talk of papers before it
const ASKS = /\b(?:last|latest|previous|what|whats|when|show|open|pull|tell|highest|target|any|repeat|close)\b/i, PAPERS = /\b(?:review\w*|records?|notes?|request\w*|obtain\w*|copy|copies|per|from|images?|labs?|see|with|compared)\b[^.?!]*$/i;
const SHOWN = /\b(?:show|whats?|what is|how|open|pull|bring|display|plot|graph|draw|tell|give|see|can|could)\b/i;
// "charge" is how the engine writes "chart", and it is billing ("Charge OCT both eyes."): it takes words that ask, and for what can be billed the ones that cannot be an order
const charged = (what: What, words: string) => what === "free" ? STORY.test(flat(words)) || CHANGED.test(flat(words)) || BESIDE.test(flat(words)) : ASKS.test(words) && (!["oct", "photo", "field", "exam", "before", "injection", "treatments", "thickness", "visit"].includes(what) || /\b(?:when|what|show|open|pull|tell)\b/i.test(words));
/** Everything in a passage that reads as a question, in order. `end` is behind its full stop or question mark. */
function readable(text: string): Found[] {
  const out: Found[] = [];
  for (const m of text.matchAll(START)) {
    const start = m.index + (m[1] ?? m[3]).length, from = m.index + m[0].length;
    if (out.length && start < out.at(-1)!.end) continue;
    const ends = [...text.slice(from).matchAll(/[.?!]+(?=\s|$)|$/g)].map((x) => from + x.index + x[0].length).slice(0, 4).reverse();     // the longest first: "Chart. Last pressure. Right eye."
    for (const end of ends) {
      const ask = read(text.slice(from, end));
      // an eye with a sentence of its own is the heading of what comes behind it: it belongs to the question only when nothing does
      if (!ask || (text.slice(end).trim() && /[.?!]\s*(?:the )?(?:right eye|left eye|both eyes|o\.?\s?[dsu])[.?!]*$/i.test(text.slice(from, end)))) continue;
      // "Chart the pressures over time.", "Chart all pressures.": without a pause behind it or a word that asks, chart is what somebody is told to do; "history of" and "curve" always need the word
      if ((ask.what === "pressures" || ask.what === "visions") && !SHOWN.test(text.slice(from, end)) && (/\b(?:curve|history of)\b/i.test(text.slice(from, end)) || !/^[,.:]/.test(text.slice(from).trimStart()) || PAPERS.test(text.slice(0, start).replace(/[.?!\s]+$/, "")))) break;
      // "Chart what is pending." is an order, "outside records, chart, what is still open" a list: these take a pause behind "chart" and the start of a sentence
      if (ask.ask && (m[3] !== undefined || !/^[,.:]/.test(text.slice(from).trimStart()))) break;
      if (/charge|shark/i.test(m[2] ?? "") && !charged(ask.what, text.slice(from, end))) break;
      if (m[3] !== undefined && (!ASKS.test(text.slice(from, end)) || PAPERS.test(text.slice(0, start)))) break;
      out.push({ ...ask, start, end, words: text.slice(start, end).trim() }); break;
    }
  }
  return out;
}
/** The questions a passage ENDS with. What stands in front of them is dictated. */
export function questions(text: string): Found[] {
  const all = readable(text), out: Found[] = []; let end = text.length;
  while (all.length && !text.slice(all.at(-1)!.end, end).trim()) { const q = all.pop()!; out.unshift(q); end = q.start; }
  return out;
}
/** The last question with something said behind it: it stays in the text, and the page offers to answer it. */
export const passed = (text: string): Found | null => allPassed(text).at(-1) ?? null;
/** All of them: the page offers the last one, and names the others. */
export const allPassed = (text: string): Found[] => { const last = questions(text); return readable(text).filter((q) => text.slice(q.end).trim() && !last.some((x) => x.start === q.start)); };
// "I reviewed the patient's" / "chart, medications.": the sentence began in the passage before. The engine likes to end a passage with a full stop, so these words hang even with one
const HANGS = /(?:\b(?:the|a|an|his|her|their|this|that|of|with|and|or|per|from|to|by|in|on|old|outside|paper|eye)|['’]s)\s*$|(?:\b(?:the|an?|his|her|their|of|with|and|or|per|from|by|old|outside)|['’]s)[,.]\s*$|\b(?:review\w*|see|records?|notes?|images?)[ ,]*$/i;
export const hangs = (before: string, text: string, q: Pick<Found, "start">) => !text.slice(0, q.start).trim() && HANGS.test(before) && !/\b(?:right|left|both|each|dry|red) eye\s*$/i.test(before);
// a value and nothing else, said right after a question about one: then that was its label, and no question ("Chart, last pressure right eye." / "18 today.")
const LABELS: What[] = ["pressure", "highest", "target", "vision", "injection", "thickness"];
const EYE = "(?:(?:the )?(?:right|left) eye|both eyes|o\\.?\\s?[dsu]\\b\\.?)", UNITS = "one|two|three|four|five|six|seven|eight|nine", SPOKEN = `(?:${UNITS}|ten|eleven|twelve|\\w+teen|(?:twenty|thirty|forty|fifty|sixty)(?:[ -](?:(?:one|two|three|four) hundred|${UNITS}|\\w+teen|ten|eleven|twelve|twenty|thirty|forty|fifty|sixty))*)`;
const NUMBER = `(?:\\d+(?:/\\d+|s)?(?:(?<=/\\d+)[+-]\\d)?(?![+\\d]|\\.\\d| ?plus (?:cell|flare|n|inj|ede|pap|foll|stain))|(?:(?:low|mid|high)[ -])?(?:teens?|twenties|thirties)|${SPOKEN}(?! plus)|hm|cf|nlp|lp|hand motions?|count\\w* fingers|(?:no )?light perception)`;
const VALUE = new RegExp(`^\\s*(?:(?:and|it['’]?s|it|is|was|today|about|around|now|in|at|low|high|below|above|under|over|between|still|down|up|to|uh|um|ok|okay|(?:the )?right|(?:the )?left|both|${EYE})[ ,:]*)*${NUMBER}\\b(?:[ ,]*(?:-? ?(?:minus|plus|-|\\+) ?|(?:and|to|or|over|today|then|now|on|in|at|was|is|mm ?hg|microns?|feet|foot|ft|millimet(?:er|re)s?(?: of mercury)?|stable|unchanged|same|the|for|both|right|left|with|without|correction|by (?:applanation|tono-?pen|i-?care)|this (?:morning|afternoon)|elevated|high|low|good|better|worse|pin ?hole|(?:days?|weeks?|months?|years?) ago|\\d+(?:st|nd|rd|th)?|january|february|march|april|may|june|july|august|september|october|november|december|${EYE}|${NUMBER})\\b))*\\s*(?:[.?!]|$)`, "i");
// "Vision OD." / a question / "20/40.": the value has a label of its own when that is the whole last sentence, of the same kind, and of no other eye
const KIND: Partial<Record<What, string>> = { pressure: "pressures?|iops?|tensions?", highest: "pressures?|iops?|tensions?", target: "target(?: pressure| iop)?", vision: "(?:visual )?acuity|visions?|va", thickness: "(?:corneal |central corneal )?thickness|pachymetry|cct" };
const side = (s: string): Eye => { for (const [re, e] of EYES) if (re.test(` ${flat(s)} `)) return e; return null; };
function labelled(before: string, asked: What, eye: Eye): boolean {
  const kind = KIND[asked]; if (!kind) return false;
  const m = new RegExp(`(?:^|[.?!;\\n]\\s*)((?:${EYE}[ ,:]*)?(?:the )?(?:eye )?(?:${kind})(?:[ ,:]*(?:today|is|was|now|in|the|of|with|without|correction|${EYE}))*)[ .,:]*$`, "i").exec(before), mine = m && side(m[1]);
  return !!m && (!mine || !eye || mine === eye);
}
const SEEN = /\d\/\d|\b(?:plus|minus|hm|cf|nlp|lp|hand|count\w*|perception|hundred)\b/i;                                    // these belong to a vision only
export function valueFirst(text: string, asked: What = "pressure", before = "", eye: Eye = null): boolean {
  const v = LABELS.includes(asked) ? VALUE.exec(text)?.[0] : null;
  if (!v || /^\s*1\.\s+\S/.test(text) || (asked !== "injection" && /\bago\b/i.test(v)) || (asked !== "vision" ? SEEN.test(v) : /\bplus\b/i.test(v) && !/\d\/\d|twenty/i.test(v))) return false;
  return !labelled(before, asked, eye);
}
/** An eye and nothing else, right after a question that named none: whose it is, nobody can tell. It stays in the text and the page says so. */
export const eyeAlone = (text: string): string | null => new RegExp(`^\\s*(?:and |(?:in|of|for) )?${EYE}\\s*[.?!]*\\s*$`, "i").test(text) ? text.trim() : null;
/** Does this passage end with a question (then it is answered at once), and with nothing dictated behind it? */
export const endsAsking = (text: string): boolean => { const q = asksIn(text).at(-1); return !!q && !text.slice(q.end).trim(); };
// "Chart, why did she stop timolol?": no wording of ours, but surely a question: "chart" at the start of a sentence, then the order of words that only a question has ("did she", "was the last"; a
// statement read with a rising voice has it the other way round: "Chart, has cataract right eye?"), a question mark, no comma, nobody spoken to, no number that may be a value, and the passage ends
// there. It is looked up in the whole record; whatever is less plain stays in the text.
const WHO = "(?:she|he|they|we|there|(?:the|this|our) (?:patient|lady|man|woman|boy|girl)|m(?:r|rs|s)_? \\w+)", OF = "(?:did|does|do|has|have|had|was|were|is|are|will)";
const FREELY = `(?:(?:why|when|who|which|what|how|where)(?: [\\w'-]+){0,4}? ${OF}(?:n't)? (?:${WHO}|(?:the|her|his|their) (?:first|last|next|latest|previous) )\\b|(?:why|when|how|where|what|who|which \\w+) did |why ${OF} (?!we |i )|(?:when|what) (?:was|were) |what happened |how many (?=[^?]* (?:did|does|do|has|have|had|was|were|is|are) )|did (?=(?:${WHO}|i|the|her|his|their|dr_|anyone|anybody|somebody|someone) )|(?:does|has|had|is|was|were|are)(?:n't)? ${WHO}\\b|do we (?:have|know) |have we |(?:tell me|look up|find out) (?:(?:about|whether|if|why|when|who|which|what|how|where)(?: [\\w'-]+){0,3}? )(?=(?:she|he|they|her|his|their|the patient|(?:did|has|have|had|was|were)) ))`;
// whole questions about her numbers (backend/app/worked_out.py) that the rules below would leave in the text for their number or their second verb
const ABOUT_HER = "who (?:saw|examined) (?:her|him|this patient|the patient) last(?: time)?|who (?:referred|sent) (?:her|him|this patient|the patient)|who(?: is|'s) (?:her|his|their) (?:pcp|primary care (?:doctor|physician)|family doctor)";
const SURE = "(?:(?:how far apart (?:are|were) (?:the|her|his|their) (?:last )?(?:[\\w-]+ )?(?:injections|shots)|(?:was|has) (?:the|her|his|their) (?:eye )?(?:pressure|iop) ever (?:been )?(?:above|over|higher than|below|under|lower than) \\d{1,2}|what was (?:the|her|his|their) (?:eye )?(?:pressure|iop|vision) when (?:we |she |he |they )?(?:(?:started|stopped) [\\w-]+|[\\w-]+ was (?:started|stopped))|(?:can|could|may) (?:she|he|they|the patient) (?:still )?(?:take|have|use|tolerate) [\\w-]+(?: [\\w-]+)?|(?:what|which) (?:eye )?(?:pressure|glaucoma) (?:drops|medications|medicines|options) (?:are left|has (?:she|he) (?:not |already )?(?:tried|had|used|failed)))(?:,? (?:in|on|for) the (?:right|left) eye|,? (?:right|left) eye)?|" + ABOUT_HER + ")";
const FREE = new RegExp(`(?:^|[.?!\\n]\\s*)(${HEY}chart[,.:]?\\s+(?:and |so |please )?(?:${SURE}(?=\\?)|${FREELY})[^.?!\\n]{0,160}\\?)\\s*$`, "i");
/** Said like a question and still no question: "what was a small tear is now sealed", "why she stopped is not clear", "how many fingers am I holding up". Such words stay in the text. */
const TOLD = /^(?:and |so |please )?(?:what (?:was|were|is|are) (?:a|an|once|thought|believed)\b|what (?:was|were) (?:[\w'-]+ ){1,4}(?:is|are) |when (?:was|were) (?:last )?(?:seen|examined|treated|asked)\b|(?:why|when|how|who) (?:she|he|they|it)\b)|\b(?:did|happened)\b.* (?:is|are|was|were|has|wants|needs) |\bam i\b|\bhow many fingers\b/i, VERB = /\b(?:is|are|was|were|has|wants|needs|agrees)\b/gi;
const NO_VALUE = /\b(?:(?:in|since|before|after|until|from|of) (?:(?:january|february|march|april|may|june|july|august|september|october|november|december) )?(?:19|20)\d\d|(?:last|past) \d{1,2} (?:days|weeks|months|years|visits))\b/gi, VALUES = /\d|\b(?:ten|eleven|twelve|\w+teen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|point|plus|minus)\b/i;
const sure = (asked: string) => new RegExp(`^(?:and |so |please )?${SURE}\\?$`, "i").test(asked) && !VALUES.test(asked.replace(/(?:above|over|higher than|below|under|lower than) \d{1,2}\b/i, ""));
const titles = (text: string) => text.replace(/\b(dr|mr|mrs|ms)\./gi, "$1_");      // their full stop ends no sentence
/** "When did she stop, timolol?": the speech engine hears a breath before a drug name as a comma. Only the one comma of the sentence, and only between "stop" or "start" and the drug it ends with ("what is she allergic to, sulfa?" is asked of the patient). */
const breath = (q: string) => q.replace(/^([^,]*\b(?:start|stop)(?:p?ed|p?ing)?), ([a-z]+)(?=[?.!]?\s*$)/i, (all, a, w) => (PARTS.has(w.toLowerCase()) ? `${a} ${w}` : all));
export function freely(text: string): Found | null {
  const m = FREE.exec(titles(text)); if (!m || questions(text).length) return null;
  const start = m.index + m[0].indexOf(m[1]), words = text.slice(start, start + m[1].length), lead = words.length - bare(words).length, asked = breath(bare(words));
  const drug = /^(?:and |so |please )?(?:can|could|may) (?:she|he|they|the patient) (?:still )?(?:take|have|use|tolerate) (.*?)(?:,? (?:in|on|for) the (?:right|left) eye|,? (?:right|left) eye)?\?$/i.exec(asked);
  if (drug && !drug[1].toLowerCase().split(" ").every((w) => PARTS.has(w))) return null;      // "could she have GCA?", "can she have surgery Friday?" is dictated
  if (!sure(asked) && (asked.length > 160 || /,|\b(?:you|your|yours|do(?:n't)? we (?:start|stop|try|add|do|switch|change|go|see|give|get|wait|keep|continue))\b/i.test(asked) || TOLD.test(asked) || (asked.match(VERB) ?? []).length > 1 || VALUES.test(asked.replace(NO_VALUE, "")))) return null;
  return { what: "free", eye: null, start, end: start + m[1].length, words: (asked === bare(words) ? words : words.slice(0, lead) + asked).trim() };
}
// One microphone for the note and for questions: "What was her last pressure?" needs no "chart" in front. The strictest rule of all, because nobody was addressed: a sentence of its own at the very end,
// in the order of words that only a question has, that asks for what a record knows (last, first, ever, when, why, how many), and EVERY word of it is one of the words below, with a thing of the record
// among them. Without that list "When did she last eat?", "Has she ever smoked?" and "When did the flashes begin?" were taken from the patient's own story (review). To allow a wording add its words.
const OPENS = "(?:(?:and|so|okay|ok|now)[ ,]+)*", TO_US = new RegExp(`^${OPENS}(?:(?:can|could|would|will) you (?:please )?)?(?:please )?(?:show|pull up|bring up|open|let me see|let[’']s see|can i see)\\b`, "i");
const TURNS = new RegExp(`^${OPENS}(?:what|when|who|why|how (?:many|long|far|much)|did|does|do we|has|had|have we|was|were|is|are)\\b`, "i");
const INVERTED = new RegExp(`^${OPENS}(?:(?:what|when|why) (?:was|were|is) (?:her|his|the|their|my)|(?:when|why|what|who|how many [\\w-]+) (?:did|has|have|had) (?:she|he|we|they|i)|who saw|(?:did|has|have|had) (?:she|he|we|they))\\b`, "i");      // these are questions also when the engine writes a full stop
const RECORD = /\b(?:last|latest|previous|prior|highest|lowest|target|first|ever|history|trend|on file|changed since|how many|when (?:did|was|were)|why (?:did|was|were)|(?:did|have|had) we|next|(?:before|after|since) (?:the|her|his|their|we|she|he) \w+|thickness|did i)\b/i;
const THINGS = new Set("pressure pressures iop iops tmax vision visions acuity oct octs scan scans field fields photo photos injection injections shot shots laser lasers slt lpi prp yag surgery surgeries operation operations treatment treatments dilated cup procedure procedures visit visits appointment appointments exam exams thickness pachymetry cct drops medication medications refraction glasses letter referral tear detachment biopsy culture plan note seen saw here cornea macula".split(" "));
const SMALL = new Set("know get dilated dilate inject injected compare ratio cup disc let let's see say what when who why how did does do has have had was were is are we she he they i me my her his him their them the a an any in of for at on to from since before after until and or please show pull bring up open can could would will you last latest previous prior highest lowest target first ever next history trend file changed many long ago much far apart time times been still it done given treated start started stop stopped stopping starting switch switched put both right left eye eyes ou od os visual retinal macular fundus eyeball cataract glaucoma corneal nerve optic outside intravitreal steroid pressure's above below over under than write plan say measure measured take taken got get miss missed there one two three four five years year months month weeks week today yet".split(" "));
SMALL.delete("one"); for (const w of ["take", "taken", "got", "yet", "put", "eyeball", "today", "still"]) SMALL.delete(w);      // "is there still ...", "what does she take": asked of the patient
const known = (w: string) => SMALL.has(w) || THINGS.has(w) || PARTS.has(w);
// "When did she stop timololol?", "... timilaw?" (the engine writes it so about once in five times): a slip in a long drug name, a larger one only right behind "start" or "stop". The answer then asks which drug was meant (Found.tsx)
const meant = (t: string) => { const [p, more] = findNames(t); return p && !more && /^[a-z]{7,}$/i.test(p.heard) && p.options[0] && edits(p.heard.toLowerCase(), p.options[0].toLowerCase()) <= (p.heard.slice(0, 3).toLowerCase() === p.options[0].slice(0, 3).toLowerCase() && /\b(?:start|stop)(?:p?ed|p?ing)? $/i.test(t.slice(0, p.start)) ? 3 : 2) ? p.heard.toLowerCase() : null; };
/** The last sentence as a question to the assistant, though nobody said "chart". */
export function plainly(text: string): Found | null {
  const m = /(?:^|[.?!\n\]]\s*)([^.?!\n\]]{8,160}[?.!])\s*$/.exec(titles(text)); if (!m) return null;
  const start = m.index + m[0].indexOf(m[1]), end = start + m[1].length, words = breath(text.slice(start, end)), orders = TO_US.test(words), t = words.replace(new RegExp(`^${OPENS}(?:(?:can|could|would|will) you (?:please )?)?`, "i"), ""), filed = /\bon file\b/i.test(t);
  const all = read(t); if (all?.ask && all.ask !== "what is still open" && !/^(?:what|compare)/.test(all.ask)) return { ...all, start, end, words: words.trim() };      // "Catch me up.", "Summarize the last three visits.": nobody says that to a patient
  if (new RegExp(`^${WAKE}\\b`, "i").test(words) || (!orders && (!TURNS.test(words) || !RECORD.test(words) || (!words.endsWith("?") && !INVERTED.test(words))))) return null;
  const parts = t.toLowerCase().replace(/\bdr_ [a-z'-]+/g, " ").replace(/[’']s\b/g, "").replace(/\b(?:above|over|below|under) \d{1,2}\b/g, "above").split(/[^a-z0-9'-]+/).filter(Boolean);
  const strange = parts.filter((w) => !known(w)); if (strange.length === 1 && strange[0] === meant(t)) parts[parts.indexOf(strange[0])] = "timolol";
  if (!filed && (!parts.every(known) || !(parts.some((w) => THINGS.has(w) || PARTS.has(w)) || /\b(?:did (?:we|i|dr_ [\w-]+) (?:do|plan|say|write|inject) (?:last time|at the last visit)|what changed since last time)\b/i.test(t))) || /\b(?:before|after) the drops\b/i.test(t) || /\byou\b/i.test(t) || /^(?:has|have|is|was|are|were)\b.*\bchanged\b/i.test(t)) return null;
  const wording = read(t), free = wording || orders ? null : freely(`Chart, ${t.replace(/[.!]$/, "?")}`);
  if (wording ? ["repeat", "close", "same", "patient", "today", "missing", "allergies", "medicines", "before"].includes(wording.what) : !free) return null;
  return { ...(wording ?? { what: "free" as const, eye: null }), start, end, words: words.trim() };
}
/** Everything a passage ends with that is asked of the assistant, addressed or not, in order. */
export function asksIn(text: string): Found[] {
  const out: Found[] = []; let rest = text;
  for (;;) { const qs = questions(rest), one = qs.length ? null : freely(rest) ?? plainly(rest), all = one ? [one] : qs; if (!all.length) return out; out.unshift(...all); rest = rest.slice(0, all[0].start); }
}
/** Plain questions with something said behind them: they stay in the text, and the page says so. */
export const plainPassed = (text: string): Found[] => { const last = asksIn(text), upto = last[0]?.start ?? text.length; return [...text.slice(0, upto).matchAll(/[.?!]+(?=\s|$)/g)].flatMap((m) => { const end = m.index + m[0].length, q = text.slice(end).trim() ? plainly(text.slice(0, end)) : null; return q ? [q] : []; }); };
/** Said right after a question that nobody was named in: somebody in the room has answered it, so it was asked of them. The whole passage must be a bare reply: "No edema." is a finding. */
const SPAN = "(?:an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|a couple(?: of)?|a few|several|\\d{1,2})", MONTH = "(?:january|february|march|april|may|june|july|august|september|october|november|december)";
const WHENCE = `(?:(?:about|around|maybe|probably|roughly|over|almost|like|it was|that was|just|i think) )*(?:${SPAN} (?:days?|weeks?|months?|years?)(?: ago)?|(?:last|this|early this|late last) (?:week|month|year|spring|summer|fall|winter|${MONTH})|(?:back )?in (?:early |late )?(?:${MONTH}|the (?:spring|summer|fall|winter))(?:(?: of)? (?:19|20)\\d\\d)?|(?:back )?in (?:19|20)\\d\\d|(?:last|this|on|since|before|after|around) (?:(?:mon|tues|wednes|thurs|fri|satur|sun)day|christmas|easter|thanksgiving|new year s?|labor day)|last night|yesterday|today|this morning|a (?:long )?while ago|long ago|years ago|months ago|weeks ago|days ago|recently|${MONTH}(?: (?:19|20)\\d\\d)?)`;
const REPLY = new RegExp(`^(?:(?:um|uh|oh|well|hmm|so) )*(?:(?:yes|yeah|yep|yup)\\b.*|(?:no|nope|nah|never|not yet|not really|no never|no not yet|not that (?:i|we) (?:know|remember)(?: of)?|none|once|twice|(?:just )?once or twice|maybe|sometimes)|(?:no )?(?:i|we) (?:think|guess|believe|don t|do not|didn t|haven t|can t|m not|am not|forgot|remember)\\b.*|(?:she|he|they) (?:said|says|told|thinks|never|did|didn t|had|has|hasn t)\\b.*|because\\b.*|${WHENCE})$`);
export const replied = (text: string): boolean => { const t = flat(text); return !!t && t.length < 160 && REPLY.test(t); };
/** "What about the left eye?", right after an answer (the caller knows that): the same question once more. */
export const other = (text: string): Found | null => { const m = new RegExp(`^\\s*(?:and )?(?:what|how) about (?:the |her |his )?(right|left) eye\\s*[?.]\\s*$`, "i").exec(text); return m && { what: "same", eye: /right/i.test(m[1]) ? "OD" : "OS", start: 0, end: text.length, words: text.trim() }; };
/** What is looked for: the question without its "chart". */
export const bare = (words: string) => words.replace(new RegExp(`^\\s*${WAKE}\\b[,.:]?\\s*`, "i"), "").trim() || words.trim();
/** The passage without its questions. */
export const without = (text: string, qs: Found[]): string =>
  qs.reduceRight((t, q) => t.slice(0, q.start).replace(/[,\s]+$/, (s) => (s.includes("\n") ? "\n" : " ")) + t.slice(q.end).trimStart(), text).replace(/ +/g, " ").trim();
/** Somebody spoke to the assistant and it did not understand: the words stay in the text, and the page says so. */
export function unclear(text: string): string | null {
  const known = readable(text);
  for (const m of titles(text).matchAll(new RegExp(`(^|[.?!\\n]\\s*)${WAKE}(?:[,.:?]|\\s+[-\u2013])?\\s+((?:\\.(?=\\d)|\\b(?:[ap]\\.m|dr|mrs?|ms)\\.(?= )|\\b[ap]\\.(?=m\\.)|[^.?!\\n])*[.?!]?)`, "gi"))) {
    const start = m.index + m[1].length, asks = (!/charge|shark/i.test(m[0]) && /^(?:get|find|check|do) /i.test(m[2])) || /^(?:please )?(?:what|when|show|open|pull|which|tell|is there|is any(?:thing)?|are there|did|do we|how|why|who|last|bring|read|catch me|fill me|give me|refresh my|summari[sz]e|anything)\b|^(?:(?:please|can you|could you|just|also)[ ,]+)*(?:remind me|do(?:n't|n\u2019t| not) (?:let me )?forget|(?:set|make|add|create)(?: me)? (?:a |another )?reminder)\b|\?$/i.test(m[2]);
    if (asks && !known.some((q) => q.start === start)) return text.slice(start, m.index + m[0].length).trim();
  }
  const bare = new RegExp(`(?:^|[.?!\\n]\\s*)(${HEY}chart)[,.?]*\\s*$`, "i").exec(text); if (bare) return bare[1];                 // "Chart," and a long breath
  const m = new RegExp(`[,;]\\s*(${HEY}chart\\b([^.?!\\n]*)[.?!]?)\\s*$`, "i").exec(text);                                       // in the middle of a sentence it may be a thing: said, not taken
  return m && !known.length && read(m[2]) ? m[1].trim() : null;
}
