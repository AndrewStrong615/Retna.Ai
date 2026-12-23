// The speech engine writes the right words in an odd form: one long run of commas, "nerve point, 3", "OS2 plus", "lensod3". The checks on the server read sentences
// and numbers, so 14 visits that raised 2 questions when typed raised 23 when spoken. This tidies the FORM of one new passage before it is shown.
// It moves signs, spaces and capitals and writes a number the usual way. It never changes, adds or drops a word, a value, an eye or a drug (e2e/speech_unit.mjs holds
// it to that). Every rule names the places it may touch; anywhere else the words stay as heard: that costs a question, a wrong tidy could cost a finding.

const PART = "lids?|lashes|conjunctivae?|corneas?|anterior chambers?|AC|iris|lens(?:e|es)?|vitreous|maculas?|optic nerves?|nerves?|discs?|vessels|periphery|IOL";
const EYE = "O[DSU]\\b|(?:right|left|both) eyes?\\b", N = "\\d{1,2}|one|two|three|four|five|six|seven|eight|nine";
const DIGIT = "zero one two three four five six seven eight nine".split(" ");
const num = (s: string) => { const i = DIGIT.indexOf(s.toLowerCase()); return i < 0 ? s : String(i); }, re = (s: string, flags = "gi") => new RegExp(s, flags);
const big = (s: string) => s[0].toUpperCase() + s.slice(1);

// "O-D", "O.S." -> "OD", "OS"; "lensod3", "ACOD trace", "NSOU" -> "lens OD 3", "AC OD trace", "NS OU"; "OS2 plus" -> "OS 2 plus"; "OS-0.7 cup" -> "OS 0.7 cup" (any other "-" may be a minus)
const SPELT = /\bO[-.]([DSU])\b(?:\.(?= [a-z\d]))?/g, GLUED = re(`\\b(${PART}|NS)-?(O[DSU])(?=\\d|\\b)`), TIED = re("\\b(O[DSU])(?:(?=\\d)|-(?=0?\\.\\d cup))");
// "2 plus cell" -> "2+ cell"
const GRADE = re("(?<![\\w.,/-])([0-4]|one|two|three|four)[ -]plus(?= (?:cells?|flare|nuclear|NS|cortical|posterior (?:sub)?capsular|PSC|SPK|papillae|follicles|injection|edema)\\b)");
// "optic nerve point 3", "nerve-point-three", "0.6 right, point 7 left": between the nerve and the number only words that belong to a cup. "Point three five" is left alone.
const CUP = re(`(\\b(?:nerves?|discs?|cups?|ratio|0\\.\\d+)(?:[ ,-]+(?:cups?|cupping|cup to disc|ratio|is|are|and|healthy|normal|pink|sharp|in the|on the|${EYE}|right|left))*)([ ,-]+)(?:zero )?point,?[ -](${N})\\b`
  + `(?![ ,-]*(?:(?:${N})\\b|to\\b|by\\b|plus|mm|milli|micron|clock|o'?clock|seconds?|minutes?|hours?|days?|weeks?|months?|years?|times|drops?|percent|[+%/:]|\\.\\d))`);
// " .3 both eyes" -> " 0.3 both eyes"; "timolol.5%"; "OS.7 cup", "0.8 with notch OS.5." (a full stop without a space behind it is no number: "flat OS.2 plus")
const DOT = /(?<=^|[\s,])\.(?=\d)/g, DOSE = /(?<=[a-z])\.(?=\d+ ?(?:%|percent\b))/gi;
const DOT_CUP = re("(?<=\\b(?:O[DSU]|d))\\.(?=\\d{1,2} c[uo]p\\b)|(?<=\\b(?:nerves?|discs?|cups?|\\.\\d)(?:\\b(?:[^.;]|\\.\\d){0,40}\\b(?:O[DSU]|d))?)\\.(?=\\d{1,2}(?: (?:cup|with|pink|both)\\b|[.,;]|$))");
// ", assessment, dry eye" -> ". Assessment: dry eye"; not in "went over the assessment, plan, and risks"
const HEAD = /(^|[.,;?!]\s+)(assessment|impression|plan)[,.:](?:\s+(?!and\b|or\b)|$)/gi;

// A full stop before a structure in a run of commas: ", cornea clear both eyes". Only when it is plain that nothing reaches across: that part names its own eye and
// goes on like a finding, the part before it (if it is a structure too) names its own, and no "no", "if", "possible" or "last year" stands open.
const FINDS = `[ ,]+(?:${EYE}|clear|flat|normal|quiet|deep|white|healthy|attached|intact|sharp|pink|trace|mild|moderate|severe|\\d)`;
const START = re(`, (?=(?:${PART})(?:${FINDS}))`), STRUCTURE = re(`\\b(?:${PART})\\b`, "i"), OWN = re(`\\b(?:${EYE})`, "i"), REST = re(`\\b(?:${EYE})|^(?:${PART})\\b|[^a-z\\d]`);
const OPEN = re(`\\b(?:no|not|without|denies|neither|any|possibl[ey]|probabl[ey]|maybe|suspect\\w*|suspicious|questionable)\\b[^,]*\\b(?:${PART})\\b`
  + "|\\b(?:if|when|unless|until|once|last|previous(?:ly)?|prior|before|ago|earlier|history|had|used to|will|would|should|plan|outside)\\b", "i");
const TURNS = /\b(?:sorry|actually|correction|correct that|i mean|meant|wait|rather|instead|make that|scratch|oops|excuse me|no,)/i;   // a correction may reach back over any comma
const stops = (sentence: string) => TURNS.test(sentence) ? sentence : sentence.split(START).reduce((done, part) => {
  const open = done.slice(done.lastIndexOf(". ") + 1);
  return done + (OWN.test(part) && part.replace(REST, "") && (OWN.test(open) || !STRUCTURE.test(open)) && !OPEN.test(open) ? ". " + big(part) : ", " + part);
});

export const RULES: [string, (t: string) => string][] = [
  ["glued", (t) => t.replace(SPELT, "O$1").replace(GLUED, (_, part, eye) => `${part} ${eye.toUpperCase()}`).replace(TIED, (_, eye) => `${eye.toUpperCase()} `)],
  ["grade", (t) => t.replace(GRADE, (_, n) => `${num(n)}+`)],
  ["dot", (t) => t.replace(DOT, "0.").replace(DOSE, " 0.").replace(DOT_CUP, " 0.")],
  ["cup", (t) => { for (let was = ""; was !== t;) { was = t; t = t.replace(CUP, (_, before, gap, n) => `${before}${gap === "-" ? " " : gap}0.${num(n)}`); } return t; }],
  ["head", (t) => t.replace(HEAD, (_, before, h) => `${before ? ". " : ""}${big(h)}: `).trimEnd()],
  ["stops", (t) => t.split(/(?<=[.;?!:]) /).map(stops).join(" ")],
];
/** One new passage of dictation, tidied. */
export const tidy = (text: string): string => RULES.reduce((t, [, rule]) => rule(t), text);
