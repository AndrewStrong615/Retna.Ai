// "Chart, last pressure right eye?": a question to the assistant, said in the middle of a dictation. Pure (e2e/assistant_unit.mjs).
// A question is taken out of the dictated text, so the rule is strict: it begins with the word "chart" at the start of a sentence, and EVERY word behind it
// belongs to one of the wordings below. Anything else stays in the text, word for word: a finding must never disappear because it sounded like a question.
export type What = "pressure" | "highest" | "target" | "vision" | "injection" | "thickness" | "allergies" | "medicines" | "visit" | "missing" | "repeat" | "close"
  | "oct" | "photo" | "field" | "exam" | "treatments" | "report";
export type Eye = "OD" | "OS" | "OU" | null;                       // null: none was named, so both are answered, each by its name
export type Ask = { what: What; eye: Eye };
export type Found = Ask & { start: number; end: number; words: string };

const WAKE = "(?:(?:hey|ok|okay|hi)[ ,]+)?(?:charts?|charte|char|charred|chard|chart's)";
const EYES: [RegExp, Eye][] = [
  [/\b(?:(?:in|of|for|on|from) )?(?:the )?(?:both eyes?|o ?u|each eye)\b/, "OU"],
  [/\b(?:(?:in|of|for|on|from) )?(?:the )?(?:(?:right|write|rite|ride|rate|wright) (?:eyes?|i|ey|hi)|o ?d|right)\b/, "OD"],   // how the speech engine writes "right eye"
  [/\b(?:(?:in|of|for|on|from) )?(?:the )?(?:(?:left|lef|lift) (?:eyes?|i|ey|hi)|o ?s|left)\b/, "OS"]];
const LEAD = /^(?:(?:please|what is|what s|whats|what was|what were|what are|what|when was|when is|is|tell me|give me|read me|read|show me|show|open up|open|pull up|bring up|put up|display|let me see|can you|could you|and|is there|are there|do we have) )+/;
const OWN = /\b(?:the|a|an|his|her|their|this|that|patient s|patients|my|any|please|for me|again please|now|currently|current|today s) ?\b/g;
const LAST = "(?:last |previous |prior |latest |most recent |earlier )?", TAIL = "(?: last time| last visit| at the last visit| from last time| from last visit| on file| list)?";
const WORDINGS: [What, string][] = [
  ["pressure", "(?:eye )?(?:pressures?|iops?|i o p|intraocular pressures?)"], ["highest", "(?:highest|maximum|max|peak) (?:eye )?(?:pressures?|iops?|i o p)|t ?max"],
  ["target", "(?:target|goal)(?: pressures?| iops?| i o p)?|(?:pressure|iop) (?:target|goal)"], ["vision", "(?:visions?|visual acuity|visual acuities|acuity|v a)"],
  ["injection", "(?:injections?|shots?)"], ["thickness", "(?:central )?(?:corneal? )?thickness(?:es)?|pachymetry|c c t"], ["allergies", "allerg(?:y|ies)|(?:patient |he |she |they )?allergic(?: to)?(?: anything| what)?"],
  ["medicines", "(?:eye )?(?:medications?|medicines?|meds|drops)"], ["visit", "(?:visits?|visit notes?|notes?|plans?|visit plan|visit s plan|assessments?)"],
  ["missing", "(?:what |what is |what s |anything |something )?(?:still |else )?(?:is )?(?:missing|left|open|forgotten)|what did i (?:forget|miss)|did i (?:forget|miss)(?: anything| something)?|(?:anything|what) else"],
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

const START = new RegExp(`(^|[.?!;,:\\n]\\s*)(${WAKE})\\b`, "gi");
// what follows a question in the same breath and may belong to it: "Chart, last pressure right eye. 18." is a dictated number, no question
const GOES_ON = /^\s*(?:[,:;-]?\s*)(?:\d|zero\b|one\b|two\b|three\b|four\b|five\b|six\b|seven\b|eight\b|nine\b|ten\b|eleven\b|twelve\b|\w+teen\b|twenty\b|thirty\b|forty\b|is\b|was\b|were\b|shows?\b|showed\b|of\b|and\b|with\b|not\b|no\b|reviewed\b)/i;
/** Every question in a passage, in order. `end` is behind its full stop or question mark. */
export function questions(text: string): Found[] {
  const out: Found[] = [];
  for (const m of text.matchAll(START)) {
    const start = m.index + m[1].length, from = m.index + m[0].length;
    if (out.length && start < out.at(-1)!.end) continue;
    const ends = [...text.slice(from).matchAll(/[.?!]+(?=\s|$)|$/g)].map((x) => from + x.index + x[0].length).slice(0, 4).reverse();     // the longest first: "Chart. Last pressure. Right eye."
    for (const end of ends) {
      const ask = read(text.slice(from, end));
      if (!ask) continue;
      if (GOES_ON.test(text.slice(end))) break;
      out.push({ ...ask, start, end, words: text.slice(start, end).trim() }); break;
    }
  }
  return out;
}
/** Does this passage end with a question (then it is answered at once), and with nothing dictated behind it? */
export const endsAsking = (text: string): boolean => { const q = questions(text).at(-1); return !!q && !text.slice(q.end).trim(); };
/** The passage without its questions. */
export const without = (text: string, qs: Found[]): string =>
  qs.reduceRight((t, q) => t.slice(0, q.start).replace(/[,\s]+$/, (s) => (s.includes("\n") ? "\n" : " ")) + t.slice(q.end).trimStart(), text).replace(/ +/g, " ").trim();
/** Somebody spoke to the assistant and it did not understand: the words stay in the text, and the page says so. */
export function unclear(text: string): string | null {
  for (const m of text.matchAll(new RegExp(START.source.replace("[.?!;,:\\n]\\s*", "[.?!\\n]\\s*") + "[,.:]?\\s+(?:what|when|show|open|pull|which|tell|is there|are there|did|do we|how|why|who|last|bring|read)\\b[^.?!\\n]*[.?!]?", "gi"))) {
    const words = m[0].slice(m[1].length).trim(); if (!questions(text).some((q) => q.start === m.index + m[1].length)) return words;
  }
  return null;
}
/** A question that was asked without an eye, and a passage that begins with one and nothing else: both together, or null when that is no question. */
export function joined(asked: string, text: string): string | null {
  const m = /^\s*(?:(?:in|of|for) )?(?:the )?(?:right eye|left eye|both eyes|o\.?\s?[dsu]\.?)\s*[.?!]+(?=\s|$)/i.exec(text); if (!m) return null;
  const whole = `${asked.replace(/[.?!,\s]+$/, "")}, ${text.trimStart()}`, q = questions(whole)[0];
  return q?.eye && q.start === 0 ? whole : null;
}
