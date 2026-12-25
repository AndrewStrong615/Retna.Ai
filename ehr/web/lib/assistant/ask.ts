// "Chart, last pressure right eye?": a question to the assistant, said in the middle of a dictation. Pure (e2e/assistant_unit.mjs).
// A question is taken out of the dictated text, so the rule is strict: it begins with the word "chart" at the start of a sentence, EVERY word behind it belongs
// to one of the wordings below, and NOTHING is said behind it, because who asks waits for the answer ("Chart, last pressure right eye. 18." is dictated). Anything
// else stays in the text, word for word: a finding must never disappear, nor lose its heading or its eye, because it sounded like a question.
export type What = "pressure" | "highest" | "target" | "vision" | "injection" | "thickness" | "allergies" | "medicines" | "visit" | "missing" | "repeat" | "close"
  | "oct" | "photo" | "field" | "exam" | "treatments" | "report";
export type Eye = "OD" | "OS" | "OU" | null;                       // null: none was named, so both are answered, each by its name
export type Ask = { what: What; eye: Eye };
export type Found = Ask & { start: number; end: number; words: string };

const HEY = "(?:(?:hey|ok|okay|hi)[ ,]+)?", WAKE = `${HEY}(?:charts?|charte|char|charred|chard|chart's)`;
const EYES: [RegExp, Eye][] = [
  [/\b(?:(?:in|of|for|on|from) )?(?:the )?(?:both eyes?|o ?u|each eye)\b/, "OU"],
  [/\b(?:(?:in|of|for|on|from) )?(?:the )?(?:(?:right|write|rite|ride|rate|wright) (?:eyes?|i|ey|hi)|o ?d)\b/, "OD"],   // how the speech engine writes "right eye"
  [/\b(?:(?:in|of|for|on|from) )?(?:the )?(?:(?:left|lef|lift) (?:eyes?|i|ey|hi)|o ?s)\b/, "OS"]];      // "right" alone may mean "correct", and "left" what remains
const LEAD = /^(?:(?:please|what is|what s|whats|what was|what were|what are|what|when was|when is|is|tell me|give me|read me|read|show me|show|open up|open|pull up|bring up|put up|display|let me see|can you|could you|and|is there|are there|do we have) )+/;
const OWN = /\b(?:the|a|an|his|her|their|this|that|patient s|patients|my|any|please|for me|again please|now|currently|current|today s) ?\b/g;
const LAST = "(?:last |previous |prior |latest |most recent |earlier )?", TAIL = "(?: last time| last visit| at the last visit| from last time| from last visit| on file| list)?";
const WORDINGS: [What, string][] = [
  ["pressure", "(?:eye )?(?:pressures?|iops?|i o p|intraocular pressures?)"], ["highest", "(?:highest|maximum|max|peak) (?:eye )?(?:pressures?|iops?|i o p)|t ?max"],
  ["target", "(?:target|goal)(?: pressures?| iops?| i o p)?|(?:pressure|iop) (?:target|goal)"], ["vision", "(?:visions?|visual acuity|visual acuities|acuity|v a)"],
  ["injection", "(?:injections?|shots?)"], ["thickness", "(?:central )?(?:corneal? )?thickness(?:es)?|pachymetry|c c t"], ["allergies", "allerg(?:y|ies)|(?:patient |he |she |they )?allergic(?: to)?(?: anything| what)?"],
  ["medicines", "(?:eye )?(?:medications?|medicines?|meds|drops)"], ["visit", "(?:visits?|visit notes?|notes?|plans?|visit plan|visit s plan|assessments?)"],
  ["missing", "(?:what |what is |what s |anything |something )(?:still |else )?(?:is )?(?:missing|left|open|forgotten)|what did i (?:forget|miss)|did i (?:forget|miss)(?: anything| something)?|(?:anything|what) else"],
  ["repeat", "repeat(?: it| that)?|say (?:it|that)|say (?:it |that )?again|again|once more"], ["close", "close(?: it| that| this)?|hide(?: it| that| this)?|thank you|thanks|stop|quiet|be quiet|never ?mind|cancel"],
  ["oct", "(?:o ?c ?t|optical coherence tomography|macular? o ?c ?t|nerve o ?c ?t)(?: scans?| macula| nerve)?|scans?"], ["photo", "(?:fundus |retinal? )?(?:photos?|pictures?|photographs?|images?)"],
  ["field", "(?:visual )?fields?(?: tests?)?"], ["exam", "(?:eye )?(?:exams?|examinations?|findings)"], ["treatments", "treatments?|(?:treatment|injection) history|lasers?"],
  ["report", "(?:outside )?reports?"]];
const ALONE: What[] = ["missing", "repeat", "close", "allergies", "medicines", "visit"];     // an eye behind these is no wording of ours
const FORMS = WORDINGS.map(([what, w]) => [what, new RegExp(`^${LAST}(?:${w})${TAIL}$`)] as const);

const flat = (s: string) => s.toLowerCase().replace(/[’']/g, " ").replace(/[^a-z0-9]+/g, " ").trim();
/** The words behind "chart" as a question, or null: one word that is not in the wordings, or two eyes, and it is none. */
export function read(words: string): Ask | null {
  let t = ` ${flat(words)} `.replace(/\bo s c t\b|\bo\.c\.t\b/g, "oct"), eye: Eye = null;
  if (/\d/.test(t)) return null;
  t = t.trim();
  for (const [what, form] of FORMS) if (form.test(t)) return { what, eye };      // before an eye is looked for: "what is left"
  for (const [re, e] of EYES) { const m = re.exec(t); if (!m) continue; if (eye) return null; eye = e; t = (t.slice(0, m.index) + " " + t.slice(m.index + m[0].length)).replace(/\s+/g, " ").trim(); }
  t = t.replace(LEAD, "").replace(OWN, "").replace(/\s+/g, " ").trim();
  const hit = FORMS.find(([, form]) => form.test(t));
  return !hit || (eye && ALONE.includes(hit[0])) ? null : { what: hit[0], eye };
}

const START = new RegExp(`(^|[.?!\\n]\\s*)(${WAKE})\\b|([,;]\\s*)(${HEY}chart)\\b`, "gi");
// In the middle of a sentence "chart" is mostly a thing ("reviewed old records, chart, medications"): there it takes words that ask, and no talk of papers before it
const ASKS = /\b(?:last|latest|previous|what|whats|when|show|open|pull|tell|highest|target|any|repeat|close)\b/i, PAPERS = /\b(?:review\w*|records?|notes?|request\w*|obtain\w*|copy|copies|per|from|eye|images?|labs?|see|with)\b[^.?!]*$/i;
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
export const passed = (text: string): Found | null => readable(text).filter((q) => text.slice(q.end).trim() && !questions(text).some((x) => x.start === q.start)).at(-1) ?? null;
// "I reviewed the patient's" / "chart, medications.": the sentence began in the passage before
const HANGS = /(?:\b(?:the|a|an|his|her|their|this|that|of|in|on|with|and|or|per|from|to|by|old|outside|paper|eye|review\w*|see|records?|notes?|images?)|['’]s)[,.]?\s*$/i;
export const hangs = (before: string, text: string, q: Found) => !text.slice(0, q.start).trim() && HANGS.test(before);
// a value and nothing else, said right after a question: then that was its label, and no question ("Chart, last pressure right eye." / "18 today.")
const EYE = "(?:(?:the )?(?:right|left) eye|both eyes|o\\.?\\s?[dsu]\\b\\.?)", NUMBER = "(?:\\d+(?:/\\d+)?(?![+\\d]| ?plus)|(?:(?:low|mid|high)[ -])?teens?|\\w+teen|(?:ten|eleven|twelve|twenty|thirty|forty)(?:[ -]\\w+)?|hm|cf|nlp|lp|hand motions?|count\\w* fingers|(?:no )?light perception)\\b";
const VALUE = new RegExp(`^\\s*(?:(?:and|it|is|was|today|about|around|now|in|at|low|high|${EYE})[ ,:]*)*${NUMBER}(?:[ ,]*(?:and|over|today|then|now|on|in|at|was|is|mm ?hg|with|without|correction|\\d+(?:st|nd|rd|th)?|january|february|march|april|may|june|july|august|september|october|november|december|${EYE}|${NUMBER}))*\\s*(?:[.?!]|$)`, "i");
export const valueFirst = (text: string) => VALUE.test(text);
/** An eye and nothing else, right after a question that named none: whose it is, nobody can tell. It stays in the text and the page says so. */
export const eyeAlone = (text: string): string | null => new RegExp(`^\\s*(?:(?:in|of|for) )?${EYE}\\s*[.?!]*\\s*$`, "i").test(text) ? text.trim() : null;
/** Does this passage end with a question (then it is answered at once), and with nothing dictated behind it? */
export const endsAsking = (text: string): boolean => { const q = questions(text).at(-1); return !!q && !text.slice(q.end).trim(); };
/** The passage without its questions. */
export const without = (text: string, qs: Found[]): string =>
  qs.reduceRight((t, q) => t.slice(0, q.start).replace(/[,\s]+$/, (s) => (s.includes("\n") ? "\n" : " ")) + t.slice(q.end).trimStart(), text).replace(/ +/g, " ").trim();
/** Somebody spoke to the assistant and it did not understand: the words stay in the text, and the page says so. */
export function unclear(text: string): string | null {
  const known = readable(text);
  for (const m of text.matchAll(new RegExp(`(^|[.?!\\n]\\s*)${WAKE}[,.:]?\\s+([^.?!\\n]*[.?!]?)`, "gi"))) {
    const start = m.index + m[1].length, asks = /^(?:what|when|show|open|pull|which|tell|is there|are there|did|do we|how|why|who|last|bring|read)\b|\?$/i.test(m[2]);
    if (asks && !known.some((q) => q.start === start)) return m[0].slice(m[1].length).trim();
  }
  return null;
}
